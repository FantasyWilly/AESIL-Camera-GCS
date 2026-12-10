"""Process-isolated capture: blocked native reads can be terminated."""
import multiprocessing as mp
import queue
import time
from dataclasses import dataclass

import cv2


def _capture_process(source, backend, open_ms, read_ms, frames, stop):
    capture = None
    try:
        if backend == cv2.CAP_GSTREAMER and source.startswith(('rtsp://', 'rtsps://')):
            try:
                from ground_station.video.receiver import RtspReceiver
                receiver = RtspReceiver(source)
            except Exception as exc:
                _publish(frames, ('status', time.monotonic(),
                                  f'OpenCV fallback; SEI unavailable ({exc})'))
                backend = cv2.CAP_FFMPEG
            else:
                try:
                    while not stop.is_set():
                        sample = receiver.read()
                        if receiver.error:
                            raise RuntimeError(receiver.error)
                        if sample is not None:
                            frame, latency, received_at = sample
                            _publish(frames, ('sei_frame', received_at, (frame, latency)))
                        else:
                            stop.wait(.003)
                finally:
                    receiver.close()
                return
        capture = cv2.VideoCapture(source, backend, [
            cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, int(open_ms),
            cv2.CAP_PROP_READ_TIMEOUT_MSEC, int(read_ms),
        ])
        if not capture.isOpened():
            raise RuntimeError("影像串流無法開啟，請確認相機位址與網路連線")
        while not stop.is_set():
            ok, frame = capture.read()
            if not ok or frame is None:
                raise RuntimeError("影像讀取失敗或連線已中斷")
            _publish(frames, ("frame", time.monotonic(), frame))
    except Exception as exc:
        _publish(frames, ("error", time.monotonic(), str(exc)))
    finally:
        if capture is not None:
            capture.release()
        # Never wait for the frame queue feeder during child exit.
        frames.cancel_join_thread()


def _publish(frames, item):
    try:
        frames.put_nowait(item)
    except queue.Full:
        try:
            frames.get_nowait()
        except queue.Empty:
            pass
        try:
            frames.put_nowait(item)
        except queue.Full:
            pass


@dataclass
class _CaptureSession:
    started_at: float
    last_frame_at: float = None
    first_frame_at: float = None


class CameraStreamController:
    def __init__(self, camera_url, use_gstreamer=True, pipeline=None,
                 open_timeout_ms=5000, read_timeout_ms=5000):
        self.camera_url = camera_url
        self.use_gstreamer = use_gstreamer
        self.pipeline = pipeline
        self.latency_ms = None
        self.receiver_name = ""
        self.open_timeout_ms = open_timeout_ms
        self.read_timeout_ms = read_timeout_ms
        self.running = False
        self._session = None
        self._process = None
        self._frames = None
        self._stop = None
        self._context = mp.get_context("spawn")

    def _build_pipeline(self):
        return self.pipeline.format(url=self.camera_url) if self.pipeline else self.camera_url

    def start(self):
        if self.running:
            return
        if self.open_timeout_ms <= 0 or self.read_timeout_ms <= 0:
            raise ValueError("影像逾時設定必須大於零")
        self.stop()
        self.latency_ms = None
        self.receiver_name = "GStreamer / SEI" if self.use_gstreamer and not self.pipeline else "OpenCV / SEI unavailable"
        backend = cv2.CAP_GSTREAMER if self.use_gstreamer else cv2.CAP_FFMPEG
        source = self._build_pipeline() if self.use_gstreamer else self.camera_url
        self._frames = self._context.Queue(maxsize=2)
        self._stop = self._context.Event()
        self._session = _CaptureSession(time.monotonic())
        self._process = self._context.Process(
            target=_capture_process,
            args=(source, backend, self.open_timeout_ms, self.read_timeout_ms,
                  self._frames, self._stop), daemon=True)
        self.running = True
        try:
            self._process.start()
        except Exception:
            self.stop()
            raise

    def stop(self):
        self.running = False
        self.latency_ms = None
        self._session = None
        process, self._process = self._process, None
        if self._stop is not None:
            self._stop.set()
            self._stop = None
        if process is not None:
            if process.pid is not None:
                if process.is_alive():
                    process.terminate()
                process.join(.1)
                if process.is_alive():
                    process.kill()
                    process.join(.1)
                if process.is_alive():
                    self._process = process
                    raise RuntimeError("影像擷取程序無法停止")
            process.close()
        if self._frames is not None:
            self._frames.cancel_join_thread()
            self._frames.close()
            self._frames = None

    def read_frame(self):
        session = self._session
        if not self.running or session is None:
            return None
        frame = None
        error = None
        # Bounded work per GUI tick even if the producer runs continuously.
        for _ in range(4):
            try:
                kind, timestamp, payload = self._frames.get_nowait()
            except queue.Empty:
                break
            if kind == "error":
                error = payload
            elif kind == 'status':
                self.receiver_name = payload
            else:
                if kind == 'sei_frame':
                    frame, self.latency_ms = payload
                else:
                    frame, self.latency_ms = payload, None
                session.last_frame_at = timestamp
                if session.first_frame_at is None:
                    session.first_frame_at = timestamp
        now = time.monotonic()
        first_deadline = session.started_at + self.open_timeout_ms / 1000
        if session.last_frame_at is None and now >= first_deadline:
            error = f"影像連線逾時：{self.open_timeout_ms / 1000:g} 秒內未收到影像"
        elif session.first_frame_at is not None and session.first_frame_at > first_deadline:
            error = f"影像連線逾時：{self.open_timeout_ms / 1000:g} 秒內未收到影像"
        elif session.last_frame_at is not None and now - session.last_frame_at >= self.read_timeout_ms / 1000:
            error = f"影像中斷：已超過 {self.read_timeout_ms / 1000:g} 秒沒有新影像"
        if error:
            self.stop()
            raise RuntimeError(error)
        return frame

    def latency_text(self):
        session = self._session
        if not self.running or session is None:
            return 'SEI latency: N/A (stream stopped)'
        if session.last_frame_at is None or time.monotonic() - session.last_frame_at > 2:
            return 'SEI latency: N/A (no frames)'
        if self.latency_ms is None:
            reason = 'no matching timestamp' if self.receiver_name == 'GStreamer / SEI' else 'OpenCV cannot read SEI'
            return f'SEI latency: N/A ({reason})'
        # Display magnitude as requested; keep the signed measurement intact.
        # Unsynchronized clocks mean this is not a calibrated transit latency.
        return f'SEI latency: {abs(self.latency_ms):.1f} ms'
