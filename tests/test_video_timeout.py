import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import multiprocessing as mp
import time
import unittest
from unittest.mock import Mock, patch
import numpy as np
from PyQt6.QtWidgets import QApplication
from ground_station import GroundStation, GroundStationWindow
from ground_station.video.stream import CameraStreamController


def blocked_capture(*args):
    # Simulate an uninterruptible native open/read/release.
    while True:
        time.sleep(1)


class VideoTimeoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.stream = CameraStreamController("rtsp://test", open_timeout_ms=5000)
        real = mp.get_context("spawn")
        context = Mock()
        context.Queue.side_effect = real.Queue
        context.Event.side_effect = real.Event
        context.Process.side_effect = lambda **kwargs: real.Process(
            target=blocked_capture, args=kwargs["args"], daemon=True)
        self.stream._context = context
        self.addCleanup(self.stream.stop)

    def test_timeout_kills_blocked_process_and_allows_immediate_retry(self):
        self.stream.start()
        process = self.stream._process
        self.assertTrue(process.is_alive())
        self.stream._session.started_at -= 6
        started = time.monotonic()
        with self.assertRaisesRegex(RuntimeError, "逾時"):
            self.stream.read_frame()
        self.assertLess(time.monotonic() - started, .6)
        self.assertIsNone(self.stream._process)
        self.assertFalse(self.stream.running)
        self.stream.start()
        self.assertTrue(self.stream.running)

    def test_stalled_read_kills_capture(self):
        self.stream.start()
        session = self.stream._session
        session.first_frame_at = session.started_at
        session.last_frame_at = session.started_at - 6
        with self.assertRaisesRegex(RuntimeError, "影像中斷"):
            self.stream.read_frame()
        self.assertIsNone(self.stream._process)

    def test_latest_frame_and_error(self):
        self.stream.start()
        frame = np.zeros((8, 8, 3), dtype=np.uint8)
        self.stream._frames.put(("frame", time.monotonic(), frame))
        deadline = time.monotonic() + 1
        received = None
        while received is None and time.monotonic() < deadline:
            received = self.stream.read_frame()
            time.sleep(.001)
        np.testing.assert_array_equal(received, frame)
        self.stream._frames.put(("error", time.monotonic(), "無法開啟"))
        time.sleep(.02)
        with self.assertRaisesRegex(RuntimeError, "無法開啟"):
            self.stream.read_frame()
        self.assertIsNone(self.stream._process)

    def test_backend_selection_and_stop_idempotent(self):
        import cv2
        self.stream.use_gstreamer = False
        self.stream.start()
        args = self.stream._context.Process.call_args.kwargs["args"]
        self.assertEqual(args[:2], ("rtsp://test", cv2.CAP_FFMPEG))
        self.stream.stop()
        self.stream.stop()

    @patch("ground_station.core.controller.XboxInputAdapter.detect", return_value=0)
    def test_gui_timeout_notifies_once_and_process_is_gone(self, detect):
        station = GroundStation()
        station.video_stream = self.stream
        window = GroundStationWindow(station)
        window._save_camera_profile = Mock()
        try:
            window.start_video_stream()
            self.stream._session.started_at -= 6
            deadline = time.monotonic() + 1
            while self.stream.running and time.monotonic() < deadline:
                self.app.processEvents()
                time.sleep(.005)
            self.assertIsNone(self.stream._process)
            self.assertTrue(window.play_video_btn.isEnabled())
            self.assertFalse(window.video_timer.isActive())
            self.assertEqual(window.log_edit.toPlainText().count("影像警告"), 1)
        finally:
            window.close()
