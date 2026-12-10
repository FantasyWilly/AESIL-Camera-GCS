"""DT TCP backend: unsolicited F0 telemetry, no invented heartbeat."""
import queue
import select
import socket
import time

from camera_lib.dt.command import Command
from camera_lib.dt.decoder import StatusDecoder
from camera_lib.telemetry import GimbalTelemetry
from .base import CameraBackend


class _PacketBuilder(Command):
    def _send(self, message_id, data):
        packet = bytes([0xAB, 0xCD, 1, 0xA0, 1, self._sequence,
                        len(data), message_id]) + data
        self._sequence = (self._sequence + 1) & 255
        return packet + bytes([sum(packet) & 255])


class DtBackend(CameraBackend):
    capabilities = frozenset({"gimbal", "reset", "down", "follow", "follow_off", "zoom"})

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._builder = _PacketBuilder()
        self._decoder = StatusDecoder()

    def encode(self, action, *args):
        builder = self._builder
        if action == "gimbal":
            yaw_delta, pitch_delta = args
            snapshot = self.get_telemetry()
            if snapshot is None or time.monotonic() - snapshot.received_at > self.telemetry_timeout:
                raise ValueError("DT 尚無有效角度回報，無法相對移動")
            yaw = max(-180, min(180, snapshot.yaw + yaw_delta)) if yaw_delta else None
            pitch = max(-90, min(90, snapshot.pitch + pitch_delta)) if pitch_delta else None
            if yaw is None and pitch is None:
                raise ValueError("DT 相對角度不能同時為零")
            return builder.set_angle(yaw=yaw, pitch=pitch)
        if action == "reset":
            return builder.center()
        if action == "down":
            return builder.down()
        if action in ("follow", "follow_off"):
            return builder.set_follow(action == "follow")
        if action == "zoom":
            if len(args) != 1 or args[0] not in (1, 2, 3):
                raise ValueError("DT 變焦值須為 1/2/3")
            return builder.zoom({1: "in", 2: "out", 3: "stop"}[args[0]])
        raise ValueError(f"DT 不支援：{action}")

    def execute(self, action, *args):
        if action not in self.capabilities:
            raise ValueError(f"DT 不支援：{action}")
        with self._queue_lock:
            error = self.get_link_error()
            if error or self._closed.is_set() or self._finish_requested.is_set():
                raise ConnectionError(error or "DT 已關閉")
            try:
                self._outgoing.put_nowait((action, args))
            except queue.Full:
                self._fail("DT 指令佇列已滿")
                raise ConnectionError(self.link_error)

    def _publish(self, data):
        for status in self._decoder.feed(data):
            snapshot = GimbalTelemetry(roll=status.roll, pitch=status.pitch,
                                       yaw=status.yaw, zoom=status.zoom,
                                       received_at=time.monotonic())
            with self._telemetry_lock:
                self._telemetry = snapshot

    def run(self, stop_event):
        try:
            while not stop_event.is_set() and not self._closed.is_set():
                if self.get_link_error():
                    break
                if self._finish_requested.is_set():
                    self.send_command(self.encode("zoom", 3))
                    break
                readable, _, _ = select.select([self.sock], [], [], .02)
                if readable:
                    try:
                        data = self.sock.recv(4096)
                    except socket.timeout:
                        continue
                    if not data:
                        self._fail("DT 已關閉 TCP 連線")
                        break
                    self._publish(data)
                try:
                    action, args = self._outgoing.get_nowait()
                except queue.Empty:
                    continue
                try:
                    packet = self.encode(action, *args)
                except ValueError as exc:
                    print(f"[DT] {exc}")
                    continue
                self.send_command(packet)
        except (OSError, ValueError) as exc:
            if not stop_event.is_set() and not self._closed.is_set():
                self._fail(f"DT 通訊失敗：{exc}")
        finally:
            stop_event.set()
            self.disconnect()
            self._finished.set()
