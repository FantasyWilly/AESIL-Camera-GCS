import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import json
import unittest
from unittest.mock import patch
from PyQt6.QtCore import QPoint, QSettings, Qt
from PyQt6.QtGui import QPixmap
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
from ground_station.ros.client import RosbridgeClient
from ground_station.ui.video_selection import SelectableVideoLabel
from ground_station import GroundStation, GroundStationWindow

app = QApplication.instance() or QApplication([])


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.client = RosbridgeClient()
        self.messages = []
        self.client.message.connect(self.messages.append)
        self.addCleanup(self.client.deleteLater)

    def test_validation_and_disconnected_guard(self):
        self.client.connect_bridge('http://localhost:9090')
        self.assertEqual(self.client.state, 'disconnected')
        self.client.call_service('/follow/start')
        self.assertEqual(len(self.messages), 2)
        self.assertFalse(self.client.pending)

    def test_payload_response_and_duplicate_guard(self):
        self.client._set_state('connected')
        with patch.object(self.client.socket, 'sendTextMessage') as send:
            self.client.call_service('/locking/start', {'bbox': dict(x=10, y=20, w=30, h=40)})
            payload = json.loads(send.call_args.args[0])
            self.assertEqual(payload['args']['bbox']['w'], 30)
            self.assertEqual(payload['op'], 'call_service')
            self.client.call_service('/locking/start', {})
            self.assertEqual(send.call_count, 1)
        self.client._receive(json.dumps(dict(op='service_response', id=payload['id'], result=True, values=dict(success=False, message='rejected'))))
        self.assertIn('失敗', self.messages[-1])
        self.assertFalse(self.client.pending)

    def test_timeout_disconnect_and_malformed_frames(self):
        for raw in ('bad', '[]', '{}'):
            self.client._receive(raw)
        self.client.pending['timeout'] = ('/follow/start', 0)
        self.client._expire()
        self.assertIn('逾時', self.messages[-1])
        self.client.pending['disconnect'] = ('/follow/stop', 999999999)
        self.client._disconnected()
        self.assertIn('結果未知', self.messages[-1])
        self.assertFalse(self.client.pending)


class SelectionTests(unittest.TestCase):
    def test_letterbox_reverse_drag_click_and_disabled(self):
        label = SelectableVideoLabel('')
        label.resize(400, 400)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setPixmap(QPixmap(400, 200))
        label.frame_size = (800, 400)
        label.set_selection_modes(True, True)
        boxes, points = [], []
        label.box_selected.connect(boxes.append)
        label.point_selected.connect(lambda x, y: points.append((x, y)))
        label.show()
        QTest.mouseClick(label, Qt.MouseButton.LeftButton, pos=QPoint(100, 50))
        self.assertFalse(points)
        QTest.mouseClick(label, Qt.MouseButton.LeftButton, pos=QPoint(100, 150))
        self.assertEqual(points, [(200, 100)])
        QTest.mousePress(label, Qt.MouseButton.LeftButton, pos=QPoint(300, 250))
        QTest.mouseRelease(label, Qt.MouseButton.LeftButton, pos=QPoint(100, 150))
        self.assertEqual(boxes, [dict(x=200, y=100, w=400, h=200)])
        label.set_selection_modes(False, False)
        QTest.mouseClick(label, Qt.MouseButton.LeftButton, pos=QPoint(200, 200))
        self.assertEqual(len(points), 1)
        label.clear()
        self.assertTrue(label.image_rect().isEmpty())
        label.close()

    def test_right_click_cancels_drag_in_any_tab(self):
        settings = QSettings('/tmp/aesil-right-click.ini', QSettings.Format.IniFormat)
        with patch.object(GroundStationWindow, 'detect_xbox'):
            window = GroundStationWindow(GroundStation(), settings=settings)
        panel, label = window.rosbridge_panel, window.video_widget
        label.setPixmap(QPixmap(400, 200))
        label.frame_size = (800, 400)
        label.set_selection_modes(True, True)
        boxes = []
        label.box_selected.connect(boxes.append)
        with patch.object(panel.client, 'call_service') as call:
            label.anchor = QPoint(100, 100)
            QTest.mouseClick(label, Qt.MouseButton.RightButton, pos=QPoint(120, 120))
            self.assertIsNone(label.anchor)
            QTest.mouseRelease(label, Qt.MouseButton.LeftButton, pos=QPoint(140, 140))
            self.assertFalse(boxes)
            call.assert_called_once_with('/locking/stop')
        window.close()

    def test_sidebar_defaults_and_tab_guard(self):
        settings = QSettings('/tmp/aesil-ros-test.ini', QSettings.Format.IniFormat)
        with patch.object(GroundStationWindow, 'detect_xbox'):
            window = GroundStationWindow(GroundStation(), settings=settings)
        panel = window.rosbridge_panel
        self.assertTrue(panel.draw.isChecked() and panel.yolo.isChecked())
        self.assertEqual(len(panel.services), 7)
        panel.client._set_state('connected')
        self.assertFalse(window.video_widget.draw_enabled)
        window.sidebar_tabs.setCurrentIndex(1)
        self.assertTrue(window.video_widget.draw_enabled)
        panel.client._disconnected()
        self.assertFalse(window.video_widget.draw_enabled)
        self.assertTrue(all(not button.isEnabled() for button in panel.actions))
        window.close()


if __name__ == '__main__':
    unittest.main()
