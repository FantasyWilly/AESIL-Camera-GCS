import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import socket
import threading
import time
import unittest
from unittest.mock import Mock, call, patch

from PyQt6.QtWidgets import QApplication

from camera_lib.ktg.communication import CommunicationController
from camera_lib.ktg.loop import loop_in_background
from ground_station import GroundStation, GroundStationWindow


class LinkLossTests(unittest.TestCase):
    def setUp(self):
        self.controller = CommunicationController("127.0.0.1", 9999, timeout=1)
        self.controller.sock.close()
        self.controller.sock = Mock()
        self.controller._connected_at = time.monotonic()
        self.addCleanup(self.controller.disconnect)

    def test_close_shutdown_first_and_is_idempotent(self):
        self.controller.disconnect()
        self.controller.disconnect()
        self.assertEqual(self.controller.sock.method_calls,
                         [call.shutdown(socket.SHUT_RDWR), call.close()])

    def test_shutdown_error_still_closes_socket(self):
        self.controller.sock.shutdown.side_effect = OSError("already disconnected")
        self.controller.disconnect()
        self.controller.sock.close.assert_called_once()

    def test_temporary_timeout_does_not_disconnect(self):
        self.controller.sock.recv.side_effect = socket.timeout()
        self.assertEqual(self.controller.loop_send_command(b"ping"), b"")
        self.assertIsNone(self.controller.get_link_error())
        self.controller.sock.close.assert_not_called()

    def test_no_initial_telemetry_times_out_and_blocks_commands(self):
        self.controller._connected_at -= 4
        self.assertIsNotNone(self.controller.get_link_error())
        self.controller.sock.close.assert_called_once()
        with self.assertRaises(ConnectionError):
            self.controller.send_command(b"old command")
        self.controller.sock.sendall.assert_not_called()

    def test_valid_telemetry_refreshes_deadline_but_invalid_data_does_not(self):
        self.controller._connected_at -= 4
        packet = b"KK" + bytes(30)
        self.controller._decode_and_publish(packet)
        self.assertIsNone(self.controller.get_link_error())
        last = self.controller.get_telemetry().received_at
        with patch("camera_lib.ktg.communication.time.monotonic", return_value=last + 4):
            self.assertFalse(self.controller._decode_and_publish(b"noise"))
            self.assertIsNotNone(self.controller.get_link_error())

    def test_eof_ends_background_loop(self):
        self.controller.sock.recv.return_value = b""
        stopped = threading.Event()
        worker = threading.Thread(target=loop_in_background,
                                  args=(self.controller, stopped), daemon=True)
        worker.start()
        worker.join(timeout=1)
        self.assertFalse(worker.is_alive())
        self.assertTrue(stopped.is_set())
        self.assertIsNotNone(self.controller.get_link_error())

    def test_send_error_is_reported_and_not_retried(self):
        self.controller.sock.sendall.side_effect = ConnectionResetError("reset")
        with self.assertRaises(ConnectionError):
            self.controller.send_command(b"command")
        self.assertIsNotNone(self.controller.get_link_error())
        self.controller.sock.sendall.assert_called_once_with(b"command")

    @patch("ground_station.camera_backends.ktg.Command")
    def test_station_drops_failed_connection_without_extra_commands(self, command):
        station = GroundStation()
        station.controller = self.controller
        station.connected = True
        self.controller._connected_at -= 4
        self.assertFalse(station.dispatch("manual", "gimbal", 5, 0))
        self.assertIsNone(station.controller)
        self.assertFalse(station.connected)
        command.GimbalControl_command.assert_not_called()
        command.MachineZoom_command.assert_not_called()

    @patch("ground_station.camera_backends.ktg.Command")
    @patch("ground_station.core.controller.create_backend")
    def test_reconnect_uses_fresh_controller_without_replaying_input(self, controller_class, command):
        station = GroundStation()
        station.controller = self.controller
        station.connected = True
        self.controller._connected_at -= 4
        station.dispatch("manual", "gimbal", 5, 0)
        with patch.object(station, "start_background_loop"):
            station.connect()
        self.assertIs(station.controller, controller_class.return_value)
        self.assertIsNone(station.link_error)
        self.assertTrue(station.connected)
        command.GimbalControl_command.assert_not_called()


class LinkLossWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    @patch("ground_station.core.controller.XboxInputAdapter.detect", return_value=0)
    def test_loss_disables_controls_and_offers_reconnect(self, detect):
        station = GroundStation()
        window = GroundStationWindow(station)
        self.addCleanup(window.close)
        controller = Mock()
        controller.get_link_error.return_value = "test link lost"
        station.controller = controller
        station.connected = True
        window.refresh_link()
        self.assertFalse(window.manual_controls.isEnabled())
        self.assertTrue(window.connect_btn.isEnabled())
        self.assertFalse(window.disconnect_btn.isEnabled())
        self.assertIn("test link lost", window.log_edit.toPlainText())
        controller.disconnect.assert_called_once()
        window.close()
        self.assertFalse(window.link_timer.isActive())
