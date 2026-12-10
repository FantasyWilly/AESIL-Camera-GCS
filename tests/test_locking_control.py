import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import json
import unittest
from unittest.mock import patch
from PyQt6.QtWidgets import QApplication
from ground_station.ros.client import RosbridgeClient
from ground_station.ros.locking import LockingControl
from ground_station.ui.video_selection import SelectableVideoLabel

app = QApplication.instance() or QApplication([])


class LockingTests(unittest.TestCase):
    def setUp(self):
        self.client = RosbridgeClient()
        self.client._set_state('connected')
        self.control = LockingControl(self.client)
        self.sent = []
        patcher = patch.object(self.client.socket, 'sendTextMessage', side_effect=lambda raw: self.sent.append(json.loads(raw)))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.client.deleteLater)

    def select(self, x):
        self.control.select('/locking/start', {'bbox': dict(x=x, y=10, w=20, h=30)}, '/locking/stop')

    def reply(self, success=True):
        self.client._receive(json.dumps(dict(op='service_response', id=self.sent[-1]['id'], result=True, values={'success': success})))

    def test_reselection_and_latest_wins_while_waiting(self):
        self.select(1)
        self.assertEqual(self.sent[-1]['service'], '/locking/stop')
        self.reply()
        self.assertEqual(self.sent[-1]['args']['bbox']['x'], 1)
        self.select(2)
        self.select(3)
        self.assertEqual(len(self.sent), 2)
        self.reply()
        self.assertEqual(self.sent[-1]['service'], '/locking/stop')
        self.select(4)
        self.reply()
        self.assertEqual(self.sent[-1]['args']['bbox']['x'], 4)
        self.reply()
        self.select(5)
        self.reply()
        self.assertEqual(self.sent[-1]['args']['bbox']['x'], 5)

    def test_cancel_clears_queued_box(self):
        self.select(1)
        self.reply()
        self.select(2)
        self.control.cancel('/locking/stop')
        self.reply()
        self.assertEqual(self.sent[-1]['service'], '/locking/stop')
        self.reply()
        self.assertEqual(len(self.sent), 3)
        self.assertIsNone(self.control.request_id)

    def test_stop_failure_timeout_disconnect_never_starts(self):
        self.select(1)
        self.reply(False)
        self.assertEqual(len(self.sent), 1)
        self.select(2)
        request_id = self.control.request_id
        self.client.pending[request_id] = ('/locking/stop', 0)
        self.client._expire()
        self.assertEqual(len(self.sent), 2)
        self.select(3)
        self.client._disconnected()
        self.reply()
        self.assertEqual(len(self.sent), 3)
        self.assertIsNone(self.control.latest)

    def test_latency_throttle_and_reset(self):
        label = SelectableVideoLabel('')
        with patch('ground_station.ui.video_selection.time.monotonic', side_effect=[1, 1.1, 1.49, 1.5, 1.6]):
            label.update_latency('10 ms')
            label.update_latency('20 ms')
            label.update_latency('30 ms')
            self.assertEqual(label.latency_text, '10 ms')
            label.update_latency('40 ms')
            self.assertEqual(label.latency_text, '40 ms')
            label.clear()
            label.update_latency('N/A')
            self.assertEqual(label.latency_text, 'N/A')
        label.close()
