import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import struct
import time
import unittest
from unittest.mock import patch

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPixmap
from PyQt6.QtWidgets import QApplication

from camera_lib.ktg.communication import CommunicationController
from ground_station import GroundStation, GroundStationWindow, VideoDisplay


def sample_packet():
    packet = bytearray(32)
    packet[:2] = b"KK"
    struct.pack_into("<hhh", packet, 5, -1234, 567, -17999)
    packet[25] = 125
    return bytes(packet)


class TelemetryTests(unittest.TestCase):
    def setUp(self):
        self.controller = CommunicationController("127.0.0.1", 9999)
        self.addCleanup(self.controller.disconnect)

    def test_split_and_concatenated_packets_decode_signed_angles_and_zoom(self):
        packet = sample_packet()
        self.assertIsNone(self.controller.get_telemetry())
        self.assertEqual(self.controller._extract_packets(packet[:9]), [])
        packets = self.controller._extract_packets(packet[9:] + packet)
        self.assertEqual(len(packets), 2)
        for complete in packets:
            self.assertTrue(self.controller._decode_and_publish(complete))
        data = self.controller.get_telemetry()
        self.assertAlmostEqual(data.pitch, -12.34)
        self.assertAlmostEqual(data.roll, 5.67)
        self.assertAlmostEqual(data.yaw, -179.99)
        self.assertAlmostEqual(data.zoom, 12.5)
        self.assertLess(time.monotonic() - data.received_at, 1)

    def test_malformed_packet_does_not_replace_last_snapshot(self):
        self.controller._decode_and_publish(sample_packet())
        previous = self.controller.get_telemetry()
        self.assertFalse(self.controller._decode_and_publish(b"KK"))
        self.assertFalse(self.controller._decode_and_publish(bytes(32)))
        self.assertIs(self.controller.get_telemetry(), previous)


class DisplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_crosshair_toggle_draws_overlay_without_modifying_pixmap(self):
        display = VideoDisplay("")
        display.setAlignment(Qt.AlignmentFlag.AlignCenter)
        display.resize(400, 300)
        frame = QPixmap(400, 200)
        frame.fill(QColor("#000000"))
        display.setPixmap(frame)
        before = display.grab().toImage()
        display.set_crosshair(True)
        after = display.grab().toImage()
        center = display.contentsRect().center()
        self.assertNotEqual(before.pixelColor(center.x() + 12, center.y()),
                            after.pixelColor(center.x() + 12, center.y()))
        self.assertEqual(display.pixmap().toImage(), frame.toImage())
        display.resize(500, 400)
        resized = display.grab().toImage()
        center = display.contentsRect().center()
        self.assertGreater(resized.pixelColor(center.x() + 12, center.y()).green(), 200)
        display.set_crosshair(False)
        self.assertEqual(display.grab().toImage().pixelColor(center.x() + 12, center.y()),
                         QColor("#000000"))
        display.clear()
        display.set_crosshair(True)
        enabled_empty = display.grab().toImage()
        display.set_crosshair(False)
        self.assertEqual(enabled_empty, display.grab().toImage())
        display.close()

    @patch("ground_station.core.controller.XboxInputAdapter.detect", return_value=0)
    def test_panel_waiting_live_stale_and_disconnected(self, detect):
        station = GroundStation()
        window = GroundStationWindow(station)
        self.addCleanup(window.close)
        controller = CommunicationController("127.0.0.1", 9999)
        self.addCleanup(controller.disconnect)
        self.assertTrue(window.crosshair_box.isEnabled())
        window.crosshair_box.setChecked(True)
        self.assertTrue(window.video_widget.crosshair_enabled)
        station.controller = controller
        station.connected = True
        window.refresh_telemetry()
        self.assertIn("等待", window.telemetry_status.text())
        controller._decode_and_publish(sample_packet())
        window.refresh_telemetry()
        self.assertEqual(window.telemetry_values["pitch"].text(), "-12.34°")
        self.assertEqual(window.telemetry_values["roll"].text(), "5.67°")
        self.assertEqual(window.telemetry_values["yaw"].text(), "-179.99°")
        self.assertEqual(window.telemetry_values["zoom"].text(), "12.5 ×")
        with patch("ground_station.ui.window.time.monotonic", return_value=controller.get_telemetry().received_at + 4):
            window.refresh_telemetry()
        self.assertIn("逾時", window.telemetry_status.text())
        self.assertTrue(all(label.text() == "—" for label in window.telemetry_values.values()))
        station.connected = False
        station.controller = None
        window.update_connection_ui()
        self.assertIn("未連線", window.telemetry_status.text())
        window.close()
        self.assertFalse(window.telemetry_timer.isActive())


if __name__ == "__main__":
    unittest.main()
