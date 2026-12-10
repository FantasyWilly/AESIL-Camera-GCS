import time
import queue
import unittest
from unittest.mock import patch
import numpy as np
from ground_station.video.stream import CameraStreamController, _CaptureSession, _capture_process


class LatencyTests(unittest.TestCase):
    def test_matching_latest_frame_and_stale_overlay(self):
        stream = CameraStreamController('rtsp://test')
        stream.running = True
        stream._session = _CaptureSession(time.monotonic())
        stream._frames = queue.Queue()
        stream.receiver_name = 'GStreamer / SEI'
        first, latest = np.zeros((2, 2, 3)), np.ones((2, 2, 3))
        stream._frames.put(('sei_frame', time.monotonic(), (first, 10)))
        stream._frames.put(('sei_frame', time.monotonic(), (latest, 20)))
        self.assertIs(stream.read_frame(), latest)
        self.assertEqual(stream.latency_text(), 'SEI latency: 20.0 ms')
        stream.latency_ms = -10
        self.assertIn('clock synchronization', stream.latency_text())
        stream.latency_ms = None
        self.assertIn('no matching timestamp', stream.latency_text())
        stream.receiver_name = 'OpenCV'
        self.assertIn('OpenCV cannot read SEI', stream.latency_text())
        stream._session.last_frame_at -= 3
        self.assertIn('no frames', stream.latency_text())
        stream.running = False
        self.assertIn('stream stopped', stream.latency_text())

    def test_default_native_and_custom_pipeline(self):
        stream = CameraStreamController('rtsp://host/live')
        self.assertEqual(stream._build_pipeline(), 'rtsp://host/live')
        stream.pipeline = 'rtspsrc location={url} ! appsink'
        self.assertEqual(stream._build_pipeline(), 'rtspsrc location=rtsp://host/live ! appsink')
