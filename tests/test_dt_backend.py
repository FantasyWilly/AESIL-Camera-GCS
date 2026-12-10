import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import socket
import struct
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import QApplication
from ground_station import GroundStation, GroundStationWindow
from ground_station.camera_backends import create_backend
from ground_station.core.config import DEFAULT_CONFIG


def reply():
    data = struct.pack("<fffhh", 1, -20, 30, 31, 10) + bytes(18)
    p = bytes([0xAB, 0xCD, 1, 1, 0xA0, 0, 34, 0xF0]) + data
    return p + bytes([sum(p) & 255])


class DtBackendTests(unittest.TestCase):
    def backend(self):
        backend = create_backend(replace(DEFAULT_CONFIG, camera_type="dt"))
        self.addCleanup(backend.disconnect)
        return backend

    def test_decode_and_relative_angles(self):
        backend = self.backend()
        backend._publish(reply()[:5])
        self.assertIsNone(backend.get_telemetry())
        backend._publish(reply()[5:])
        self.assertEqual(backend.get_telemetry().zoom, 3.1)
        p = backend.encode("gimbal", 5, -5)
        self.assertEqual(struct.unpack("<ffB", p[8:-1]), (35, -25, 3))
        self.assertEqual(backend.encode("zoom", 2)[8:-1], bytes([0, 2, 0, 0]))
        self.assertEqual(backend.encode("follow_off")[8:-1], bytes([0]))

    def test_requires_angles_and_filters_actions(self):
        backend = self.backend()
        with self.assertRaises(ValueError):
            backend.encode("gimbal", 5, 0)
        with self.assertRaises(ValueError):
            backend.execute("laser", 1)

    def test_idle_has_no_query_and_finish_stops_zoom(self):
        backend = self.backend()
        a, b = socket.socketpair()
        backend.sock.close()
        backend.sock = a
        backend._connected_at = time.monotonic()
        self.addCleanup(b.close)
        stop = threading.Event()
        worker = threading.Thread(target=backend.run, args=(stop,))
        worker.start()
        try:
            b.sendall(reply())
            deadline = time.monotonic() + 1
            while backend.get_telemetry() is None and time.monotonic() < deadline:
                time.sleep(.01)
            b.settimeout(.08)
            with self.assertRaises(socket.timeout):
                b.recv(100)
            backend.execute("zoom", 1)
            b.settimeout(1)
            self.assertEqual(b.recv(100)[8:12], bytes([0, 1, 0, 0]))
            backend.finish()
            self.assertEqual(b.recv(100)[8:12], bytes(4))
        finally:
            stop.set()
            backend.disconnect()
            worker.join(1)
        self.assertFalse(worker.is_alive())

    def test_dt_profile_in_gui(self):
        app = QApplication.instance() or QApplication([])
        station = GroundStation()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        settings = QSettings(directory.name + "/dt.ini", QSettings.Format.IniFormat)
        window = GroundStationWindow(station, settings=settings)
        try:
            window.camera_combo.setCurrentIndex(window.camera_combo.findData("dt"))
            window.apply_camera_defaults()
            self.assertEqual(window.ip_edit.text(), "100.52.155.200")
            self.assertEqual(window.port_edit.text(), "2000")
            self.assertEqual(station.config.camera_type, "dt")
        finally:
            window.close()


if __name__ == "__main__":
    unittest.main()
