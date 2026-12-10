"""Common camera actions and a single background TCP reader/writer.

The existing KTG transport supplies connection health and socket cleanup.
Each backend supplies its own packets, framing and telemetry decoder.
"""
import queue
import select
import socket
import threading
import time

from camera_lib.ktg.communication import CommunicationController


COMMON_ACTIONS = frozenset({
    "gimbal", "reset", "down", "follow", "zoom", "focus",
    "track_start", "track_stop", "laser",
})


class CameraBackend(CommunicationController):
    capabilities = COMMON_ACTIONS

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._outgoing = queue.Queue(maxsize=32)
        self._queue_lock = threading.RLock()
        self._finish_requested = threading.Event()
        self._finished = threading.Event()

    def encode(self, action, *args):
        raise NotImplementedError

    def heartbeat(self):
        raise NotImplementedError

    def execute(self, action, *args):
        if action not in self.capabilities:
            raise ValueError(f"此相機不支援操作：{action}")
        packet = self.encode(action, *args)
        with self._queue_lock:
            error = self.get_link_error()
            if error or self._closed.is_set() or self._finish_requested.is_set():
                raise ConnectionError(error or "相機連線已關閉")
            try:
                self._outgoing.put_nowait(packet)
            except queue.Full:
                self._fail("相機指令佇列已滿，已中止連線")
                raise ConnectionError(self.link_error)

    def disconnect(self):
        with self._queue_lock:
            super().disconnect()
            self._clear_queue()

    def _clear_queue(self):
        while True:
            try:
                self._outgoing.get_nowait()
            except queue.Empty:
                return

    def finish(self, timeout=0.3):
        """Discard pending motion; let the worker send only zoom-stop, bounded."""
        with self._queue_lock:
            self._clear_queue()
            self._finish_requested.set()
        self._finished.wait(timeout)

    def run(self, stop_event):
        next_poll = 0.0
        try:
            while not stop_event.is_set() and not self._closed.is_set():
                if self.get_link_error():
                    break
                if self._finish_requested.is_set():
                    self.send_command(self.encode("zoom", 3))
                    break
                # At most one queued operation per pass; keep reading responses.
                try:
                    packet = self._outgoing.get_nowait()
                except queue.Empty:
                    packet = None
                if packet is not None:
                    self.send_command(packet)
                if time.monotonic() >= next_poll:
                    self.send_command(self.heartbeat())
                    next_poll = time.monotonic() + 0.2
                readable, _, _ = select.select([self.sock], [], [], 0.02)
                if readable:
                    try:
                        data = self.sock.recv(4096)
                    except socket.timeout:
                        continue
                    if not data:
                        self._fail("GCU 已關閉 TCP 連線")
                        break
                    for packet in self._extract_packets(data):
                        self._decode_and_publish(packet)
        except (OSError, ValueError) as exc:
            if not stop_event.is_set() and not self._closed.is_set():
                self._fail(f"相機通訊失敗：{exc}")
        finally:
            stop_event.set()
            self.disconnect()
            self._finished.set()
