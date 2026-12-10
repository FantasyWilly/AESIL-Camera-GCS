import socket
import struct
import threading
import time
import unittest
from unittest.mock import patch

from camera_lib.dt import Command, GimbalAngles, CameraError


def status(roll=1, pitch=-20, yaw=30):
    data = struct.pack("<fff", roll, pitch, yaw) + bytes(22)
    packet = bytes([0xAB, 0xCD, 1, 1, 0xA0, 0, 34, 0xF0]) + data
    return packet + bytes([sum(packet) & 255])


class GimbalTests(unittest.TestCase):
    def setUp(self):
        self.server = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.server.bind(("127.0.0.1", 0))
        self.server.settimeout(1)
        self.gimbal = Command("127.0.0.1", self.server.getsockname()[1], .05, transport="udp")

    def tearDown(self):
        self.gimbal.close()
        self.server.close()

    def test_absolute_packet_and_flags(self):
        self.gimbal.set_angle(30, -20)
        packet, _ = self.server.recvfrom(100)
        self.assertEqual(packet[:8], bytes([0xAB, 0xCD, 1, 0xA0, 1, 0, 9, 0x33]))
        self.assertEqual(struct.unpack("<ffB", packet[8:-1]), (30, -20, 3))
        self.assertEqual(packet[-1], sum(packet[:-1]) & 255)
        self.gimbal.down()
        packet, _ = self.server.recvfrom(100)
        self.assertEqual(struct.unpack("<ffB", packet[8:-1]), (0, -90, 2))
        self.gimbal.center()
        packet, _ = self.server.recvfrom(100)
        self.assertEqual(struct.unpack("<ffB", packet[8:-1]), (0, 0, 3))

    def test_tcp_zoom_command_payloads(self):
        for direction, value in (("in", 1), ("out", 2), ("stop", 0)):
            self.gimbal.zoom(direction)
            packet, _ = self.server.recvfrom(100)
            self.assertEqual(packet[6:8], bytes([4, 0x3A]))
            self.assertEqual(packet[8:-1], bytes([0, value, 0, 0]))
            self.assertEqual(packet[-1], sum(packet[:-1]) & 255)
        with self.assertRaises(ValueError):
            self.gimbal.zoom("invalid")

    def test_follow_on_off(self):
        for enabled in (True, False):
            self.gimbal.set_follow(enabled)
            packet, _ = self.server.recvfrom(100)
            self.assertEqual(packet[6:9], bytes([1, 0x31, int(enabled)]))
            self.assertEqual(len(packet), 10)
            self.assertEqual(packet[-1], sum(packet[:-1]) & 255)
        with self.assertRaises(ValueError):
            self.gimbal.set_follow(1)
        with self.assertRaises(ValueError):
            self.gimbal.set_follow("invalid")

    def test_zoom_ratios_in_status(self):
        packet = bytearray(status())
        struct.pack_into("<hh", packet, 20, 31, 20)
        packet[-1] = sum(packet[:-1]) & 255
        decoded = Command.decode_status(packet)
        self.assertEqual(decoded.zoom, 3.1)
        self.assertEqual(decoded.thermal_zoom, 2.0)
        with patch.object(self.gimbal, "get_status", return_value=decoded):
            self.assertEqual(self.gimbal.get_status().zoom, 3.1)
        with self.assertRaises(ValueError):
            self.gimbal.zoom("20")

    def test_status_validation(self):
        self.assertEqual(Command.decode_status(status()), GimbalAngles(1, -20, 30))
        damaged = bytearray(status())
        damaged[10] ^= 1
        self.assertIsNone(Command.decode_status(damaged))
        self.assertIsNone(Command.decode_status(status(yaw=float("nan"))))
        self.assertIsNone(Command.decode_status(status()[:-1]))

    def test_step_uses_status_and_checks_limits(self):
        with patch.object(self.gimbal, "get_angles", return_value=GimbalAngles(0, -20, 30)):
            self.gimbal.step(5, -5)
            packet, _ = self.server.recvfrom(100)
            self.assertEqual(struct.unpack("<ffB", packet[8:-1]), (35, -25, 3))
            with self.assertRaises(ValueError):
                self.gimbal.step(200, 0)

    def test_missing_status_prevents_motion(self):
        with self.assertRaises(CameraError):
            self.gimbal.step(5, 0)
        self.server.settimeout(.05)
        with self.assertRaises(socket.timeout):
            self.server.recvfrom(100)

    def test_invalid_absolute_angles(self):
        for kwargs in ({"yaw": 181}, {"pitch": -91}, {"yaw": float("nan")}, {}):
            with self.assertRaises(ValueError):
                self.gimbal.set_angle(**kwargs)


class TcpGimbalTests(unittest.TestCase):
    def test_background_receives_without_query_and_allows_writes(self):
        from camera_lib.dt.loop import start_background, stop_background
        received = []
        done = threading.Event()
        with socket.socket() as server:
            server.bind(("127.0.0.1", 0))
            server.listen()
            def serve():
                with server.accept()[0] as connection:
                    connection.settimeout(.02)
                    while not done.is_set():
                        try:
                            connection.sendall(status())
                            data = connection.recv(100)
                            if data:
                                received.append(data)
                        except socket.timeout:
                            pass
                        except OSError:
                            break
                        done.wait(.01)
            worker = threading.Thread(target=serve)
            worker.start()
            gimbal = Command("127.0.0.1", server.getsockname()[1], .5)
            stop, receiver = start_background(gimbal)
            try:
                self.assertEqual(gimbal.get_status().yaw, 30)
                self.assertEqual(received, [])  # no invented query packet
                gimbal.center()
                deadline = time.monotonic() + 1
                while not received and time.monotonic() < deadline:
                    time.sleep(.01)
                self.assertEqual(received[0][7], 0x33)
            finally:
                stop_background(gimbal, stop, receiver)
                done.set()
                worker.join(2)
            self.assertFalse(receiver.is_alive())
            self.assertFalse(worker.is_alive())

    def test_fragmented_status_and_tcp_command(self):
        packets = []
        with socket.socket() as server:
            server.bind(("127.0.0.1", 0))
            server.listen()
            server.settimeout(2)
            def serve():
                with server.accept()[0] as connection:
                    connection.settimeout(2)
                    data = b""
                    while len(data) < 18:
                        data += connection.recv(18 - len(data))
                    packets.append(data)
                    time.sleep(.03)
                    connection.sendall(b"noise" + status()[:6])
                    time.sleep(.03)
                    connection.sendall(status()[6:] + status(yaw=40))
            worker = threading.Thread(target=serve)
            worker.start()
            try:
                with Command("127.0.0.1", server.getsockname()[1], 1) as gimbal:
                    gimbal.set_angle(30, -20)
                    self.assertEqual(gimbal.get_angles(), GimbalAngles(1, -20, 40))
                self.assertEqual(struct.unpack("<ffB", packets[0][8:-1]), (30, -20, 3))
            finally:
                worker.join(3)
            self.assertFalse(worker.is_alive())

    def test_stream_framing_bad_checksum_and_split_header(self):
        gimbal = Command()
        bad = bytearray(status())
        bad[-1] ^= 1
        self.assertEqual(gimbal._extract_statuses(b"noise" + bad + b"\xab"), [])
        self.assertEqual(gimbal._extract_statuses(status()[1:]),
                         [GimbalAngles(1, -20, 30)])

    def test_tcp_eof_is_reported(self):
        with socket.socket() as server:
            server.bind(("127.0.0.1", 0))
            server.listen()
            def serve():
                connection, _ = server.accept()
                connection.close()
            worker = threading.Thread(target=serve)
            worker.start()
            with Command("127.0.0.1", server.getsockname()[1], 1) as gimbal:
                with self.assertRaises(CameraError):
                    gimbal.get_angles()
                self.assertIsNone(gimbal._socket)
            worker.join(2)


if __name__ == "__main__":
    unittest.main()
