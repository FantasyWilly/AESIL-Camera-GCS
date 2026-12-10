import threading
import unittest
from unittest.mock import Mock

from camera_lib.ktg.communication import CommunicationController


class CommunicationConcurrencyTests(unittest.TestCase):
    def test_control_send_does_not_wait_for_telemetry_receive(self):
        controller = CommunicationController("127.0.0.1", 9999)
        controller.sock.close()
        controller.sock = Mock()
        receiving = threading.Event()
        release_receive = threading.Event()
        sent = threading.Event()

        def receive(_size):
            receiving.set()
            release_receive.wait(timeout=3)
            return b""

        def send_control():
            controller.send_command(b"control")
            sent.set()

        controller.sock.recv.side_effect = receive
        receiver = threading.Thread(
            target=controller.loop_send_command, args=(b"telemetry",), daemon=True)
        sender = threading.Thread(target=send_control, daemon=True)
        receiver.start()
        try:
            self.assertTrue(receiving.wait(timeout=1))
            sender.start()
            self.assertTrue(sent.wait(timeout=1), "Control blocked behind telemetry recv")
            self.assertFalse(release_receive.is_set())
        finally:
            release_receive.set()
            receiver.join(timeout=2)
            if sender.ident is not None:
                sender.join(timeout=2)
        controller.sock.sendall.assert_any_call(b"telemetry")
        controller.sock.sendall.assert_any_call(b"control")


if __name__ == "__main__":
    unittest.main()
