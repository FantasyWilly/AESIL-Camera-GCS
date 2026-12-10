"""DT command set: angles, zoom, follow, relative steps."""
import struct

from camera_lib.dt.communication import CommunicationController, _number


class Command(CommunicationController):
    def set_angle(self, yaw=None, pitch=None, follow=False):
        if yaw is None and pitch is None:
            raise ValueError("Specify yaw or pitch")
        if not isinstance(follow, bool):
            raise ValueError("follow must be bool")
        flags = (1 if yaw is not None else 0) | (2 if pitch is not None else 0)
        flags |= 4 if follow else 0
        yaw = 0.0 if yaw is None else _number(yaw, -180, 180, "yaw")
        pitch = 0.0 if pitch is None else _number(pitch, -90, 90, "pitch")
        return self._send(0x33, struct.pack("<ffB", yaw, pitch, flags))

    def zoom(self, direction):
        """ICD 0x3A: continuous visible-light zoom via the gimbal controller."""
        commands = {"stop": 0, "in": 1, "out": 2}
        if direction not in commands:
            raise ValueError("zoom direction must be in, out or stop")
        return self._send(0x3A, bytes([0, commands[direction], 0, 0]))

    def set_follow(self, enabled):
        """ICD 0x31: enable/disable following the aircraft heading."""
        if not isinstance(enabled, bool):
            raise ValueError("enabled must be bool")
        return self._send(0x31, bytes([int(enabled)]))

    def center(self):
        return self.set_angle(yaw=0, pitch=0)

    def down(self):
        return self.set_angle(pitch=-90)

    def step(self, yaw_delta=0, pitch_delta=0):
        _number(yaw_delta, -360, 360, "yaw_delta")
        _number(pitch_delta, -180, 180, "pitch_delta")
        if yaw_delta == 0 and pitch_delta == 0:
            raise ValueError("Specify a non-zero step")
        current = self.get_angles()
        # Validate the resulting absolute target; do not silently clamp it.
        return self.set_angle(
            yaw=current.yaw + yaw_delta if yaw_delta else None,
            pitch=current.pitch + pitch_delta if pitch_delta else None,
        )

