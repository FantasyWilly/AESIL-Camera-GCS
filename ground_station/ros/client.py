"""Event-driven rosbridge service transport; independent of camera control."""
import json
import time
import uuid

from PyQt6.QtCore import QObject, QTimer, QUrl, pyqtSignal
from PyQt6.QtWebSockets import QWebSocket


class RosbridgeClient(QObject):
    state_changed = pyqtSignal(str)
    message = pyqtSignal(str)
    service_finished = pyqtSignal(str, bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.socket = QWebSocket(parent=self)
        self.state = 'disconnected'
        self.pending = {}
        self.socket.connected.connect(lambda: self._set_state('connected'))
        self.socket.disconnected.connect(self._disconnected)
        self.socket.errorOccurred.connect(self._error)
        self.socket.textMessageReceived.connect(self._receive)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._expire)
        self.timer.start(250)
        self.deadline = 0

    def _set_state(self, state):
        self.state = state
        self.state_changed.emit(state)

    def connect_bridge(self, url):
        parsed = QUrl(url.strip())
        if parsed.scheme() not in ('ws', 'wss') or not parsed.host() or not parsed.isValid():
            self.message.emit('請輸入有效的 ws:// 或 wss:// ROS2 Bridge URL')
            return
        if self.state != 'disconnected':
            return
        self.deadline = time.monotonic() + 10
        self._set_state('connecting')
        self.socket.open(parsed)

    def disconnect_bridge(self):
        self.socket.abort()
        self._disconnected()

    def _disconnected(self):
        for service, _ in self.pending.values():
            self.message.emit(f'{service}：連線中斷，結果未知')
        self.pending.clear()
        if self.state != 'disconnected':
            self._set_state('disconnected')

    def _error(self, _error):
        self.message.emit(f'ROS2 Bridge：{self.socket.errorString()}')
        self.disconnect_bridge()

    def call_service(self, service, args=None):
        service = service.strip()
        if self.state != 'connected':
            self.message.emit('請先連線 ROS2 Bridge')
            return
        if not service.startswith('/') or any(c.isspace() for c in service):
            self.message.emit('Service 名稱須以 / 開頭且不可含空白')
            return
        if any(name == service for name, _ in self.pending.values()):
            self.message.emit(f'{service}：等待前次回覆')
            return
        request_id = str(uuid.uuid4())
        self.pending[request_id] = (service, time.monotonic() + 10)
        self.socket.sendTextMessage(json.dumps(dict(op='call_service', service=service,
                                                   args=args or {}, id=request_id)))
        self.message.emit(f'{service}：請求已送出，等待回覆')
        return request_id

    def _receive(self, raw):
        try:
            payload = json.loads(raw)
        except (ValueError, TypeError):
            return
        if not isinstance(payload, dict) or payload.get('op') != 'service_response':
            return
        pending = self.pending.pop(payload.get('id'), None)
        if pending is None:
            return
        values = payload.get('values', {})
        success = payload.get('result') is True and isinstance(values, dict) and values.get('success') is True
        detail = values.get('message', '') if isinstance(values, dict) else str(values)
        self.message.emit(f'{pending[0]}：{"已接受" if success else "失敗"} — {detail}')
        self.service_finished.emit(payload['id'], success)

    def _expire(self):
        now = time.monotonic()
        if self.state == 'connecting' and now >= self.deadline:
            self.message.emit('ROS2 Bridge 連線逾時')
            self.disconnect_bridge()
        for request_id, (service, deadline) in list(self.pending.items()):
            if now >= deadline:
                del self.pending[request_id]
                self.message.emit(f'{service}：回覆逾時，結果未知（不自動重送）')
                self.service_finished.emit(request_id, False)
