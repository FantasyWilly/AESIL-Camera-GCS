"""Hardware-free regression tests; run with python -m unittest discover -s tests."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pygame
from PyQt6.QtWidgets import QApplication, QPushButton

from ground_station import GroundStation, GroundStationWindow
from ground_station.core.config import DEFAULT_CONFIG
from ground_station.core.inputs import XboxInputAdapter


class ControlTests(unittest.TestCase):
    def setUp(self):
        self.station = GroundStation()
        self.station.controller = Mock()
        self.station.controller.get_link_error.return_value = None
        self.station.connected = True

    def test_manual_and_xbox_share_connection(self):
        self.station.dispatch("xbox", "down")
        self.station.dispatch("manual", "reset")
        self.station.controller.execute.assert_any_call("down")
        self.station.controller.execute.assert_any_call("reset")

    def test_single_gimbal_commands_do_not_lock_out_other_input(self):
        self.station.dispatch("manual", "gimbal", 5, 0)
        self.station.dispatch("xbox", "gimbal", -5, 0)
        self.assertEqual(self.station.controller.execute.call_count, 2)
        self.assertNotIn("gimbal", self.station._owners)

    def test_zoom_ownership_and_emergency_stop(self):
        self.station.dispatch("manual", "zoom", 1)
        self.station.dispatch("xbox", "zoom", 3)
        self.station.controller.execute.assert_called_once_with("zoom", 1)
        self.station.stop_motion()
        self.station.controller.execute.assert_called_with("zoom", 3)
        self.assertFalse(any(c.args[0] == "gimbal" for c in self.station.controller.execute.call_args_list))
        self.assertFalse(self.station._owners)

    @patch("ground_station.core.controller.create_backend")
    def test_failed_gcu_connect_can_retry(self, controller_class):
        station = GroundStation()
        controller_class.return_value.connect.side_effect = OSError("connection failed")
        with self.assertRaises(OSError):
            station.connect()
        self.assertIsNone(station.controller)
        self.assertFalse(station.connected)
        controller_class.return_value.disconnect.assert_called_once()
        controller_class.return_value.connect.side_effect = None
        with patch.object(station, "start_background_loop"):
            station.connect()
        self.assertTrue(station.connected)

    @patch("ground_station.core.controller.XboxInputAdapter")
    def test_xbox_connects_without_gcu_and_is_idempotent(self, adapter_class):
        station = GroundStation()
        station.connect_xbox()
        station.connect_xbox()
        adapter_class.return_value.start.assert_called_once()
        self.assertFalse(station.connected)
        station.disconnect_xbox()
        adapter_class.return_value.stop.assert_called_once()

    def test_gcu_disconnect_preserves_xbox(self):
        adapter = self.station.xbox_adapter = Mock()
        controller = self.station.controller
        self.station.disconnect()
        self.assertIs(self.station.xbox_adapter, adapter)
        adapter.stop.assert_not_called()
        self.assertFalse(self.station.dispatch("xbox", "down"))
        controller.execute.assert_not_called()


class XboxTests(unittest.TestCase):
    def setUp(self):
        self.send = Mock()
        self.adapter = XboxInputAdapter(None, DEFAULT_CONFIG, dispatch=self.send)
        self.device = Mock()
        self.device.get_instance_id.return_value = 42
        self.device.get_name.return_value = "Test Xbox"
        self.device.get_numhats.return_value = 1
        self.device.get_hat.return_value = (0, 0)
        self.device.get_numaxes.return_value = 6
        self.axes = {4: -1, 5: -1}
        self.device.get_axis.side_effect = lambda axis: self.axes[axis]
        self.pg = patch("ground_station.core.inputs.pygame", wraps=pygame).start()
        self.addCleanup(patch.stopall)
        self.pg.JOYDEVICEREMOVED = pygame.JOYDEVICEREMOVED
        self.pg.JOYBUTTONDOWN = pygame.JOYBUTTONDOWN
        self.pg.display.init = Mock()
        self.pg.joystick.init = Mock()
        self.pg.joystick.get_count = Mock(return_value=1)
        self.pg.joystick.Joystick = Mock(return_value=self.device)
        self.pg.event.pump = Mock()
        self.pg.event.clear = Mock()
        self.pg.event.get = Mock(return_value=[])

    def test_missing_device_is_retryable(self):
        self.pg.joystick.get_count.return_value = 0
        with self.assertRaises(RuntimeError):
            self.adapter.start()
        self.assertFalse(self.adapter.running)
        self.pg.joystick.get_count.return_value = 1
        self.adapter.start()
        self.assertTrue(self.adapter.running)

    def test_idle_hat_release_and_trigger_release(self):
        self.adapter.start()
        self.adapter.poll()
        self.send.assert_not_called()
        self.device.get_hat.return_value = (1, 0)
        self.adapter.poll()
        self.send.assert_called_with("gimbal", 5, 0)
        self.send.reset_mock()
        self.device.get_hat.return_value = (0, 0)
        self.adapter.poll()
        self.send.assert_not_called()
        self.axes[5] = 1
        self.adapter.poll()
        self.send.assert_called_with("zoom", 1)
        self.axes[5] = -1
        self.adapter.poll()
        self.send.assert_called_with("zoom", 3)
        self.send.reset_mock()
        self.adapter.poll()
        self.send.assert_not_called()

    def test_unplug_releases_device_and_motion(self):
        self.adapter.start()
        self.pg.event.get.return_value = [SimpleNamespace(
            type=pygame.JOYDEVICEREMOVED, instance_id=42)]
        with self.assertRaises(RuntimeError):
            self.adapter.poll()
        self.assertFalse(self.adapter.running)
        self.assertIsNone(self.adapter.joystick)
        self.device.quit.assert_called_once()
        self.assertFalse(any(call.args[0] == "gimbal" for call in self.send.call_args_list))
        self.send.assert_any_call("zoom", 3)

    def test_other_controller_events_are_ignored(self):
        self.adapter.start()
        self.pg.event.get.return_value = [SimpleNamespace(
            type=pygame.JOYBUTTONDOWN, instance_id=99, button=0)]
        self.adapter.poll()
        self.send.assert_not_called()

    def test_speed_and_direction_change_emit_only_final_direction(self):
        self.adapter.start()
        self.device.get_hat.return_value = (1, 0)
        self.adapter.poll()
        self.send.reset_mock()
        self.pg.event.get.return_value = [SimpleNamespace(
            type=pygame.JOYBUTTONDOWN, instance_id=42, button=5)]
        self.device.get_hat.return_value = (-1, 0)
        self.adapter.poll()
        self.send.assert_called_once_with("gimbal", -6, 0)

    def test_level_change_and_release_emit_nothing(self):
        self.adapter.start()
        self.device.get_hat.return_value = (1, 0)
        self.adapter.poll()
        self.send.reset_mock()
        self.pg.event.get.return_value = [SimpleNamespace(
            type=pygame.JOYBUTTONDOWN, instance_id=42, button=5)]
        self.device.get_hat.return_value = (0, 0)
        self.adapter.poll()
        self.send.assert_not_called()

    def test_level_changes_while_held_wait_for_next_press(self):
        self.adapter.start()
        self.device.get_hat.return_value = (1, 0)
        self.adapter.poll()
        self.send.reset_mock()
        self.pg.event.get.return_value = [SimpleNamespace(
            type=pygame.JOYBUTTONDOWN, instance_id=42, button=5)] * 2
        self.adapter.poll()
        self.send.assert_not_called()
        self.pg.event.get.return_value = []
        self.device.get_hat.return_value = (0, 0)
        self.adapter.poll()
        self.send.assert_not_called()
        self.device.get_hat.return_value = (1, 0)
        self.adapter.poll()
        self.send.assert_called_once_with("gimbal", 7, 0)

    def test_speed_at_limit_does_not_resend_motion(self):
        self.adapter.start()
        self.adapter.gimbal_speed = DEFAULT_CONFIG.gimbal_speed_max
        self.device.get_hat.return_value = (1, 0)
        self.adapter.poll()
        self.send.reset_mock()
        self.pg.event.get.return_value = [SimpleNamespace(
            type=pygame.JOYBUTTONDOWN, instance_id=42, button=5)]
        self.adapter.poll()
        self.send.assert_not_called()


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    @patch("ground_station.core.controller.XboxInputAdapter.detect", return_value=0)
    def test_manual_press_release_and_close_send_only_one_gimbal_command(self, detect):
        station = GroundStation()
        window = GroundStationWindow(station)
        station.controller = Mock()
        station.controller.get_link_error.return_value = None
        station.connected = True
        window.update_connection_ui()
        right = next(b for b in window.findChildren(QPushButton) if b.text() == "→")
        right.click()
        controller = station.controller
        window.close()
        controller.execute.assert_called_once_with("gimbal", 5, 0)

    @patch("ground_station.core.controller.XboxInputAdapter.detect", return_value=0)
    def test_ui_state_manual_with_xbox_and_cleanup(self, detect):
        station = GroundStation()
        window = GroundStationWindow(station)
        self.assertFalse(window.manual_controls.isEnabled())
        self.assertTrue(window.xbox_connect_btn.isEnabled())
        self.assertFalse(window.disconnect_btn.isEnabled())
        self.assertEqual(sum(b.text() == "斷線" for b in window.findChildren(QPushButton)), 2)
        self.assertNotIn("detected 1", window.log_edit.toPlainText())
        station.connected = True
        station.controller = Mock()
        station.controller.get_link_error.return_value = None
        station.xbox_adapter = Mock()
        window.update_connection_ui()
        self.assertTrue(window.manual_controls.isEnabled())
        window.disconnect_xbox()
        self.assertTrue(window.manual_controls.isEnabled())
        window.close()
        self.assertFalse(station.connected)
        self.assertFalse(window.xbox_timer.isActive())
        self.assertFalse(window.detect_timer.isActive())


if __name__ == "__main__":
    unittest.main()
