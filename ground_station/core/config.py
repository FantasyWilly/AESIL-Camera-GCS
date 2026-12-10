"""Default settings for the ground station package."""

from dataclasses import dataclass


@dataclass(frozen=True)
class GroundStationConfig:
    device_ip: str = "192.168.51.135"
    device_port: int = 9999
    camera_url: str = "rtsp://192.168.51.135:8554/live/stream"
    # XF defaults: fill in the addresses of your XF camera.
    xf_device_ip: str = "192.167.20.29"
    xf_device_port: int = 9999
    xf_camera_url: str = "rtsp://192.167.20.29:8554/live/stream"

    # DT defaults: fill in the addresses of your DT camera.
    dt_device_ip: str = "100.52.155.200"
    dt_device_port: int = 2000
    dt_camera_url: str = "rtsp://100.52.155.170:554"
    use_gstreamer: bool = True
    # None selects the native GStreamer receiver with SEI timestamps.
    # A custom pipeline retains the OpenCV path (SEI unavailable).
    gstreamer_pipeline: str = None
    gimbal_speed_min: int = 1
    gimbal_speed_max: int = 12
    gimbal_speed_default: int = 5
    video_fps: int = 25
    video_open_timeout_ms: int = 5000
    video_read_timeout_ms: int = 5000
    gcu_io_timeout: float = 1.0
    gcu_telemetry_timeout: float = 3.0
    camera_type: str = "ktg"
    xf_response_size: int = 72


DEFAULT_CONFIG = GroundStationConfig()
