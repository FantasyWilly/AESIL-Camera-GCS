"""Shared normalized gimbal telemetry snapshot."""
from dataclasses import dataclass


@dataclass(frozen=True)
class GimbalTelemetry:
    roll: float
    yaw: float
    pitch: float
    zoom: float
    received_at: float

