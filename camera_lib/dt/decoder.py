"""DT F0 telemetry and TCP framing (ICD V1.14)."""
import math
import struct
from dataclasses import dataclass

@dataclass(frozen=True)
class GimbalAngles:
    roll: float
    pitch: float
    yaw: float
    zoom: float = 0.0
    thermal_zoom: float = 0.0


def decode_status(packet):
    if len(packet) < 9 or packet[:2] != b"\xab\xcd":
        return None
    length = packet[6]
    if len(packet) != length + 9 or length != 34:
        return None
    if packet[2] != 1 or packet[3:5] != b"\x01\xa0" or packet[7] != 0xF0:
        return None
    if sum(packet[:-1]) & 0xFF != packet[-1]:
        return None
    roll, pitch, yaw = struct.unpack_from("<fff", packet, 8)
    if not all(math.isfinite(v) for v in (roll, pitch, yaw)):
        return None
    if not (-90 <= pitch <= 90 and -180 <= yaw <= 180):
        return None
    visible, thermal = struct.unpack_from("<hh", packet, 20)
    return GimbalAngles(roll, pitch, yaw, visible / 10.0, thermal / 10.0)



class StatusDecoder:
    def __init__(self):
        self._buffer = bytearray()

    def clear(self):
        self._buffer.clear()

    def feed(self, data):
        """Frame TCP bytes: tolerate fragmented packets, noise and coalescing."""
        self._buffer.extend(data)
        statuses = []
        while len(self._buffer) >= 2:
            start = self._buffer.find(b"\xab\xcd")
            if start < 0:
                self._buffer[:] = b"\xab" if self._buffer[-1:] == b"\xab" else b""
                break
            del self._buffer[:start]
            if len(self._buffer) < 8:
                break
            length = self._buffer[6] + 9
            if len(self._buffer) < length:
                break
            packet = bytes(self._buffer[:length])
            if sum(packet[:-1]) & 255 != packet[-1]:
                del self._buffer[0]
                continue
            del self._buffer[:length]
            angles = decode_status(packet)
            if angles is not None:
                statuses.append(angles)
        return statuses

