"""Public entry points, loaded lazily so capture workers avoid UI/input imports."""
from importlib import import_module

_EXPORTS = {
    "GroundStation": ("core.controller", "GroundStation"),
    "GroundStationWindow": ("ui.window", "GroundStationWindow"),
    "VideoDisplay": ("ui.video_display", "VideoDisplay"),
    "CameraStreamController": ("video.stream", "CameraStreamController"),
    "ControlMode": ("core.inputs", "ControlMode"),
}
__all__ = list(_EXPORTS)


def __getattr__(name):
    if name not in _EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module, attribute = _EXPORTS[name]
    value = getattr(import_module(f".{module}", __name__), attribute)
    globals()[name] = value
    return value
