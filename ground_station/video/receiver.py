"""Latest-frame GStreamer receiver adapted from AESIL-GCS, with PTS-matched SEI."""
from collections import OrderedDict
import threading
import time

import numpy as np

from ground_station.video.sei import read_timestamps

class RtspReceiver:
    def __init__(self, url, latency_ms=50):
        import gi
        gi.require_version('Gst', '1.0')
        gi.require_version('GstVideo', '1.0')
        from gi.repository import Gst, GstVideo
        Gst.init(None)
        self.Gst, self.GstVideo = Gst, GstVideo
        self._lock = threading.Lock()
        self._sei_frames = OrderedDict()
        self._latest = None
        self.error = None
        self.pipeline = Gst.parse_launch(
            'rtspsrc name=source protocols=tcp ! rtph264depay ! '
            'h264parse ! video/x-h264,stream-format=byte-stream,alignment=au ! '
            'identity name=encoded ! avdec_h264 ! videoconvert ! video/x-raw,format=BGR ! '
            'appsink name=frames emit-signals=true max-buffers=1 drop=true sync=false'
        )
        source = self.pipeline.get_by_name('source')
        source.set_property('location', url)
        source.set_property('latency', max(0, int(latency_ms)))
        self.pipeline.get_by_name('encoded').get_static_pad('src').add_probe(
            Gst.PadProbeType.BUFFER | Gst.PadProbeType.EVENT_DOWNSTREAM, self._sei)
        self.pipeline.get_by_name('frames').connect('new-sample', self._sample)
        self._bus = self.pipeline.get_bus()
        if self.pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            self.close()
            raise RuntimeError('Cannot start RTSP receiver')

    def _sei(self, pad, info):
        if info.type & self.Gst.PadProbeType.EVENT_DOWNSTREAM:
            event = info.get_event()
            if event.type == self.Gst.EventType.SEGMENT:
                with self._lock:
                    self._sei_frames.clear()
            return self.Gst.PadProbeReturn.OK
        buffer = info.get_buffer()
        if buffer is None or buffer.pts == self.Gst.CLOCK_TIME_NONE:
            return self.Gst.PadProbeReturn.OK
        try:
            stamps = read_timestamps(buffer.extract_dup(0, buffer.get_size()))
            # Ambiguous metadata must never be assigned to a decoded frame.
            stamp = stamps[0] if len(stamps) == 1 else None
        except ValueError:
            stamp = None
        with self._lock:
            if buffer.has_flags(self.Gst.BufferFlags.DISCONT):
                self._sei_frames.clear()
            self._sei_frames[buffer.pts] = stamp
            while len(self._sei_frames) > 512:
                self._sei_frames.popitem(last=False)
        return self.Gst.PadProbeReturn.OK

    def _sample(self, sink):
        sample = sink.emit('pull-sample')
        if sample is None:
            return self.Gst.FlowReturn.EOS
        received_ns = time.time_ns()
        buffer = sample.get_buffer()
        try:
            video = self.GstVideo.VideoInfo.new_from_caps(sample.get_caps())
            data = buffer.extract_dup(0, buffer.get_size())
            frame = np.ndarray((video.height, video.width, 3), dtype=np.uint8,
                               buffer=data, offset=video.offset[0],
                               strides=(video.stride[0], 3, 1)).copy()
            with self._lock:
                stamp = self._sei_frames.pop(buffer.pts, None)
                latency = None if stamp is None else (received_ns - stamp[1]) / 1e6
                self._latest = (frame, latency, time.monotonic())
        except Exception as exc:
            self.error = f'RTSP frame conversion failed: {exc}'
            return self.Gst.FlowReturn.ERROR
        return self.Gst.FlowReturn.OK

    def read(self):
        message = self._bus.pop_filtered(self.Gst.MessageType.ERROR | self.Gst.MessageType.EOS)
        if message is not None:
            if message.type == self.Gst.MessageType.ERROR:
                error, _ = message.parse_error()
                self.error = error.message
            else:
                self.error = 'RTSP stream ended'
        with self._lock:
            latest, self._latest = self._latest, None
        return latest

    def close(self):
        self.pipeline.set_state(self.Gst.State.NULL)
        with self._lock:
            self._latest = None
            self._sei_frames.clear()
