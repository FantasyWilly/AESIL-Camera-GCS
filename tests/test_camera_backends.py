import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import queue
import socket
import struct
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from unittest.mock import Mock, patch

from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import QApplication

from ground_station import GroundStation, GroundStationWindow
from ground_station.camera_backends import create_backend
from ground_station.camera_backends.ktg import KtgBackend
from ground_station.camera_backends.xf import XfBackend
from ground_station.core.config import DEFAULT_CONFIG
from camera_lib.ktg.command import Command
from camera_lib.xf.protocol import build_packet, calculate_crc


def xf_reply():
    packet = bytearray(72)
    packet[:2] = b"\x8a\x5e"
    struct.pack_into("<hhh", packet, 16, -900, 123, -456)
    struct.pack_into("<H", packet, 59, 125)
    return bytes(packet)


class BackendTests(unittest.TestCase):
    def backend(self, kind):
        backend = create_backend(replace(DEFAULT_CONFIG, camera_type=kind))
        self.addCleanup(backend.disconnect)
        return backend

    def test_ktg_preserves_gimbal_bytes_and_yaw_pitch_order(self):
        backend = self.backend("ktg")
        sink = Mock()
        expected = Command.GimbalControl_command(sink, yaw_speed=-50, pitch_speed=20)
        self.assertEqual(backend.encode("gimbal", -5, 2), expected)
        self.assertEqual(backend.heartbeat(), b"KK\x01\x97")

    def test_xf_preserves_supplied_axis_encoding_and_crc(self):
        backend = self.backend("xf")
        packet = backend.encode("gimbal", -5, 2)
        self.assertEqual(packet, build_packet(0x00, pitch=2, yaw=-5, enable_request=True))
        self.assertEqual(struct.unpack_from("<hh", packet, 7), (200, -500))
        self.assertEqual(int.from_bytes(packet[-2:], "big"), calculate_crc(packet[:-2]))
        self.assertEqual(packet[11], 4)
        self.assertEqual(backend.heartbeat()[11], 0)

    def test_common_and_xf_specific_commands(self):
        backend = self.backend("xf")
        for action, args, code, params in [
            ("reset", (), 3, b""), ("down", (), 0x13, b""),
            ("follow", (), 0x12, b""), ("zoom", (1,), 0x22, b"\x01"),
            ("zoom", (2,), 0x23, b"\x01"), ("zoom", (3,), 0x24, b"\x01"),
            ("focus", (4,), 0x26, b"\x01"), ("laser", (1,), 0x81, b"\x02"),
            ("laser", (0,), 0x81, b"\x00"), ("osd", (1,), 0x73, b"\x01"),
            ("osd", (0,), 0x73, b"\x00"), ("calibrate", (), 1, b""),
            ("lock", (), 0x11, b""),
        ]:
            with self.subTest(action=action, args=args):
                self.assertEqual(backend.encode(action, *args),
                                 build_packet(code, params, enable_request=True))

    def test_tracking_converts_center_size_without_video_division_by_zero(self):
        backend = self.backend("xf")
        packet = backend.encode("track_start", 4096, 4096, 20, 20)
        self.assertEqual(packet[69:72], b"\x17\x01\x01")
        coords = struct.unpack_from("<HHHH", packet, 72)
        low, high = int(4086 / 8191 * 10000), int(4106 / 8191 * 10000)
        self.assertEqual(coords, (low, low, high, high))
        self.assertEqual(backend.encode("track_stop")[69:72], b"\x17\x01\x00")

    def test_split_coalesced_and_noisy_xf_telemetry(self):
        backend = self.backend("xf")
        packet = xf_reply()
        self.assertEqual(backend._extract_packets(b"garbage\x8a"), [])
        self.assertEqual(backend._extract_packets(packet[1:20]), [])
        packets = backend._extract_packets(packet[20:] + packet)
        self.assertEqual(packets, [packet, packet])
        self.assertTrue(backend._decode_and_publish(packets[-1]))
        snapshot = backend.get_telemetry()
        self.assertAlmostEqual(snapshot.roll, 1.23)
        self.assertAlmostEqual(snapshot.pitch, -4.56)
        self.assertAlmostEqual(snapshot.yaw, -9)
        self.assertAlmostEqual(snapshot.zoom, 12.5)

    def test_xf_response_size_is_configurable(self):
        backend = create_backend(replace(DEFAULT_CONFIG, camera_type="xf", xf_response_size=80))
        self.addCleanup(backend.disconnect)
        packet = xf_reply() + bytes(8)
        self.assertEqual(backend._extract_packets(packet[:72]), [])
        self.assertEqual(backend._extract_packets(packet[72:] + packet), [packet, packet])

    def test_unsupported_action_and_closed_session_never_enqueue(self):
        backend = self.backend("ktg")
        with self.assertRaises(ValueError):
            backend.execute("osd", 1)
        backend.execute("gimbal", 5, 0)
        backend.disconnect()
        self.assertTrue(backend._outgoing.empty())
        with self.assertRaises(ConnectionError):
            backend.execute("gimbal", 5, 0)

    def test_queue_overflow_disconnects_and_drops_pending_commands(self):
        backend = self.backend("xf")
        for _ in range(32):
            backend.execute("gimbal", 5, 0)
        with self.assertRaises(ConnectionError):
            backend.execute("gimbal", 5, 0)
        self.assertTrue(backend._closed.is_set())
        self.assertTrue(backend._outgoing.empty())

    def test_worker_owns_io_and_publishes_telemetry_then_exits_on_eof(self):
        backend = self.backend("xf")
        backend.sock.close()
        backend.sock = Mock()
        backend._connected_at = time.monotonic()
        backend.sock.recv.side_effect = [xf_reply()[:25], xf_reply()[25:], b""]
        backend.execute("gimbal", 5, 0)
        backend.sock.sendall.assert_not_called()  # UI path only queues bytes.
        stop = threading.Event()
        with patch("ground_station.camera_backends.base.select.select", return_value=([backend.sock], [], [])):
            worker = threading.Thread(target=backend.run, args=(stop,))
            worker.start()
            worker.join(timeout=2)
        self.assertFalse(worker.is_alive())
        self.assertIsNotNone(backend.get_telemetry())
        sent = [c.args[0] for c in backend.sock.sendall.call_args_list]
        self.assertEqual(sent.count(backend.encode("gimbal", 5, 0)), 1)
        self.assertTrue(stop.is_set())
        self.assertIsNotNone(backend.get_link_error())

    def test_finish_discards_motion_and_sends_only_zoom_stop(self):
        backend = self.backend("xf")
        backend.sock.close()
        backend.sock = Mock()
        backend.execute("gimbal", 5, 0)
        backend.finish(timeout=0)
        backend.run(threading.Event())
        backend.sock.sendall.assert_called_once_with(backend.encode("zoom", 3))


class CameraSelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    @patch("ground_station.core.controller.XboxInputAdapter.detect", return_value=0)
    def test_profiles_capabilities_and_selection_guards(self, detect):
        with tempfile.TemporaryDirectory() as directory:
            settings = QSettings(directory + "/profiles.ini", QSettings.Format.IniFormat)
            station = GroundStation()
            window = GroundStationWindow(station, settings=settings)
            try:
                window.ip_edit.setText("192.0.2.10")
                window.url_edit.setText("rtsp://ktg/test")
                window.camera_combo.setCurrentIndex(1)
                self.assertEqual(station.config.camera_type, "xf")
                self.assertEqual(window.ip_edit.text(), DEFAULT_CONFIG.xf_device_ip)
                window.ip_edit.setText("192.0.2.20")
                window.url_edit.setText("rtsp://xf/test")
                self.assertTrue(all(not button.isHidden() for button, action in window.action_buttons.items()
                                    if action == "osd"))
                window.camera_combo.setCurrentIndex(0)
                self.assertEqual(window.ip_edit.text(), "192.0.2.10")
                self.assertEqual(window.url_edit.text(), "rtsp://ktg/test")
                self.assertTrue(all(button.isHidden() for button, action in window.action_buttons.items()
                                    if action == "osd"))
                window.camera_combo.setCurrentIndex(1)
                self.assertEqual(window.ip_edit.text(), "192.0.2.20")
                station.video_stream.running = True
                window.update_connection_ui()
                self.assertFalse(window.camera_combo.isEnabled())
                with self.assertRaises(ValueError):
                    station.select_camera("ktg")
                station.video_stream.running = False
                station.connected = True
                window.update_connection_ui()
                self.assertFalse(window.camera_combo.isEnabled())
                station.connected = False
            finally:
                window.close()
            restored = GroundStationWindow(GroundStation(), settings=settings)
            try:
                self.assertEqual(restored.ip_edit.text(), "192.0.2.10")
                restored.camera_combo.setCurrentIndex(1)
                self.assertEqual(restored.ip_edit.text(), "192.0.2.20")
            finally:
                restored.close()
