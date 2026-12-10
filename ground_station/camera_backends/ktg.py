"""KTG camera mapping. Preserve existing byte encoding and control values."""
from camera_lib.ktg.command import Command
from .base import CameraBackend


class _PacketCollector:
    def send_command(self, packet):
        self.packet = bytes(packet)


class KtgBackend(CameraBackend):
    def heartbeat(self):
        return b"\x4b\x4b\x01\x97"

    def encode(self, action, *args):
        sink = _PacketCollector()
        functions = {
            "reset": Command.Netural_command, "down": Command.Down_command,
            "follow": Command.FollowHeader_command, "zoom": Command.MachineZoom_command,
            "focus": Command.MachineFocucomand, "laser": Command.Laser_command,
            "track_start": Command.StartTracking_command,
            "track_stop": Command.StopTracking_command,
        }
        if action == "gimbal":
            yaw, pitch = args
            Command.GimbalControl_command(sink, yaw_speed=yaw * 10, pitch_speed=pitch * 10)
        else:
            try:
                function = functions[action]
            except KeyError:
                raise ValueError(f"KTG 不支援：{action}") from None
            function(sink, *args)
        return sink.packet
