"""DT connection, serialized writes and telemetry snapshots."""
import math
import socket
import threading
import time

from camera_lib.dt.decoder import StatusDecoder, decode_status


class CameraError(RuntimeError):
    """The camera rejected a request or could not be reached."""


def _number(value, low, high, name, integer=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")
    if not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{name} must be between {low} and {high}")
    if integer and int(value) != value:
        raise ValueError(f"{name} must be an integer")
    return int(value) if integer else value



class CommunicationController:
    def __init__(self, host="100.52.155.200", port=2000, timeout=2.0,
                 transport="tcp"):
        if transport not in ("tcp", "udp"):
            raise ValueError("transport must be tcp or udp")
        self.transport = transport
        self._decoder = StatusDecoder()
        self._send_lock = threading.Lock()
        self._state_lock = threading.Condition()
        self._telemetry = None
        self._received_at = 0.0
        self._background = False
        self.link_error = None
        self.host = host
        self.port = _number(port, 1, 65535, "port", True)
        self.timeout = _number(timeout, 0.001, 3600, "timeout")
        self._socket = None
        self._sequence = 0

    def _connect(self):
        if self._socket is None:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM
                                 if self.transport == "tcp" else socket.SOCK_DGRAM)
            try:
                sock.settimeout(self.timeout)
                sock.connect((self.host, self.port))
            except OSError:
                sock.close()
                raise
            self._socket = sock
        return self._socket

    def _send(self, message_id, data):
        with self._send_lock:
            return self._send_locked(message_id, data)

    def _send_locked(self, message_id, data):
        header = bytes([0xAB, 0xCD, 1, 0xA0, 1, self._sequence,
                        len(data), message_id])
        packet = header + data
        packet += bytes([sum(packet) & 0xFF])
        try:
            sock = self._connect()
            if self.transport == "tcp":
                sock.sendall(packet)
            else:
                sock.send(packet)
        except OSError as exc:
            self.close()
            raise CameraError(f"Gimbal {self.transport.upper()}: {exc}") from exc
        self._sequence = (self._sequence + 1) & 0xFF
        return packet

    def receive_status(self):
        """Wait for a newly received status; discard already queued datagrams.

        ICD defines continuous F0 reports, but no explicit status query.
        No undocumented heartbeat or motion command is sent to request status.
        """
        try:
            sock = self._connect()
            self._decoder.clear()
            sock.setblocking(False)
            try:
                for _ in range(256):
                    try:
                        queued = sock.recv(4096)
                        if self.transport == "tcp" and not queued:
                            raise ConnectionError("Gimbal closed TCP connection")
                    except BlockingIOError:
                        break
                else:
                    raise CameraError("Too much queued gimbal data; try again")
            finally:
                sock.settimeout(self.timeout)
            deadline = time.monotonic() + self.timeout
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise CameraError("No valid fresh gimbal status received")
                sock.settimeout(remaining)
                data = sock.recv(4096)
                if self.transport == "tcp":
                    if not data:
                        raise ConnectionError("Gimbal closed TCP connection")
                    statuses = self._decoder.feed(data)
                    if statuses:
                        return statuses[-1]
                else:
                    angles = decode_status(data)
                    if angles is not None:
                        return angles
        except OSError as exc:
            if not isinstance(exc, (socket.timeout, BlockingIOError)):
                self.close()
            raise CameraError(f"Gimbal status unavailable: {exc}") from exc
        finally:
            if self._socket is not None:
                self._socket.settimeout(self.timeout)

    def connect(self):
        try:
            self._connect()
        except OSError as exc:
            raise CameraError(f"DT connection failed: {exc}") from exc

    def get_link_error(self):
        return self.link_error

    def publish_status(self, status):
        with self._state_lock:
            self._telemetry = status
            self._received_at = time.monotonic()
            self._state_lock.notify_all()

    def get_angles(self):
        if not self._background:
            return self.receive_status()
        deadline = time.monotonic() + self.timeout
        with self._state_lock:
            while True:
                if self.link_error:
                    raise CameraError(self.link_error)
                if self._telemetry is not None and time.monotonic() - self._received_at <= self.timeout:
                    return self._telemetry
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise CameraError("No fresh DT telemetry available")
                self._state_lock.wait(remaining)

    def get_status(self):
        return self.get_angles()

    # Compatibility hooks used by earlier callers and packet tests.
    decode_status = staticmethod(decode_status)

    def _extract_statuses(self, data):
        return self._decoder.feed(data)

    def close(self):
        self._decoder.clear()
        if self._socket is not None:
            if self.transport == "tcp":
                try:
                    self._socket.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            self._socket.close()
            self._socket = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
