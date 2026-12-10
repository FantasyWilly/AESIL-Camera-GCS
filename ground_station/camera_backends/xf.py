"""XF packet adapter. Preserve the supplied protocol builder's axis layout."""
import time

from camera_lib.xf.protocol import build_packet
from camera_lib.xf.decoder import decode_gcu_response
from camera_lib.telemetry import GimbalTelemetry
from .base import CameraBackend, COMMON_ACTIONS


class XfBackend(CameraBackend):
    capabilities = COMMON_ACTIONS | {"calibrate", "lock", "osd"}
    response_size = 72

    def heartbeat(self):
        return build_packet(0x00, enable_request=True)

    def encode(self, action, *args):
        options = {"enable_request": True}
        parameters = b""
        if action == "gimbal":
            yaw, pitch = args
            return build_packet(0x00, pitch=pitch, yaw=yaw, **options)
        if action in ("reset", "down", "follow", "calibrate", "lock"):
            command = {"reset": 0x03, "down": 0x13, "follow": 0x12,
                       "calibrate": 0x01, "lock": 0x11}[action]
        elif action == "zoom":
            try:
                command = {1: 0x22, 2: 0x23, 3: 0x24}[args[0]]
            except KeyError:
                raise ValueError("XF 只支援放大、縮小、停止變焦") from None
            parameters = b"\x01"
        elif action == "focus":
            if args != (4,):
                raise ValueError("XF 僅提供自動聚焦")
            command, parameters = 0x26, b"\x01"
        elif action in ("laser", "osd"):
            command = 0x81 if action == "laser" else 0x73
            parameters = bytes([2 if action == "laser" and args[0] else int(bool(args[0]))])
        elif action in ("track_start", "track_stop"):
            command = 0x17
            parameters = b"\x01\x01" if action == "track_start" else b"\x01\x00"
            if action == "track_start":
                # Common ROI uses KTG's 0..8191 center/size coordinates.
                # XF builder converts these corner coordinates to 0..10000.
                x, y, width, height = args
                if width <= 0 or height <= 0:
                    raise ValueError("追蹤框尺寸必須大於零")
                x0, y0 = max(0, x - width / 2), max(0, y - height / 2)
                x1, y1 = min(8191, x + width / 2), min(8191, y + height / 2)
                if not (0 <= x0 < x1 <= 8191 and 0 <= y0 < y1 <= 8191):
                    raise ValueError("追蹤框超出影像範圍")
                options.update(x0=x0, y0=y0, x1=x1, y1=y1, width=8191, height=8191)
            else:
                options.update(x0=0, y0=0, x1=0, y1=0, width=8191, height=8191)
        else:
            raise ValueError(f"XF 不支援：{action}")
        return build_packet(command, parameters=parameters, **options)

    def _extract_packets(self, data):
        self.recv_buffer.extend(data)
        packets = []
        while len(self.recv_buffer) >= 2:
            start = self.recv_buffer.find(b"\x8a\x5e")
            if start < 0:
                self.recv_buffer[:] = b"\x8a" if self.recv_buffer[-1:] == b"\x8a" else b""
                break
            del self.recv_buffer[:start]
            # Existing decoder documents a minimum 72-byte reply but not a
            # length field. Keep framing configurable instead of guessing it.
            length = self.response_size
            if len(self.recv_buffer) < length:
                break
            packets.append(bytes(self.recv_buffer[:length]))
            del self.recv_buffer[:length]
        return packets

    def _decode_and_publish(self, packet):
        decoded = decode_gcu_response(packet)
        if "error" in decoded:
            return False
        snapshot = GimbalTelemetry(
            roll=decoded["rollangle"], yaw=decoded["yawangle"],
            pitch=decoded["pitchangle"], zoom=decoded["zoom"],
            received_at=time.monotonic(),
        )
        with self._telemetry_lock:
            self._telemetry = snapshot
        return True
