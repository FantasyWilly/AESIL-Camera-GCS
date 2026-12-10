"""ROS2 sidebar composition and service bindings."""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QLabel, QLineEdit
from ground_station.ros.client import RosbridgeClient
from ground_station.ros.locking import LockingControl
from .widgets import ToggleSwitch, make_card, make_button


class RosbridgePanel(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.client = RosbridgeClient(self)
        self.locking = LockingControl(self.client, self)
        self.settings = window.settings
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(12)
        card, body = make_card('01  /  連線 ROS2 Bridge')
        body.addWidget(QLabel('ROS2Bridge URL'))
        self.url = QLineEdit(self.settings.value('rosbridge/url', 'ws://127.0.0.1:9090'))
        body.addWidget(self.url)
        self.status = QLabel('● 未連線')
        body.addWidget(self.status)
        self.connect_button = make_button('連線 ROS2 Bridge', self.toggle_connection, 'primary')
        body.addWidget(self.connect_button)
        layout.addWidget(card)
        card, body = make_card('02  /  ROS2 Service')
        self.services = {}
        for name in ('locking/select_yolo', 'locking/start', 'locking/stop', 'follow/start', 'follow/stop', 'ringpass/start', 'ringpass/stop'):
            field = QLineEdit(self.settings.value('rosbridge/' + name, '/' + name))
            field.setToolTip('/' + name)
            field.setAccessibleName(name)
            field.editingFinished.connect(self.save_settings)
            body.addWidget(field)
            self.services[name] = field
        layout.addWidget(card)
        card, body = make_card('03  /  Image & Control')
        self.draw = ToggleSwitch('手動框選')
        self.yolo = ToggleSwitch('YOLO 選取')
        for toggle in (self.draw, self.yolo):
            toggle.setChecked(True)
            toggle.toggled.connect(self.sync_selection)
            body.addWidget(toggle)
        hint = QLabel('拖曳：框選／直接更換鎖定目標\n點擊：選取 YOLO 目標\n右鍵：取消鎖定（Stop Locking）\n座標以原始影格像素傳送。')
        hint.setObjectName('muted')
        hint.setWordWrap(True)
        body.addWidget(hint)
        self.actions = []
        for title, service in [('Call Stop Locking', 'locking/stop'), ('Call Start Follow', 'follow/start'), ('Call Stop Follow', 'follow/stop'), ('Call Start RingPass', 'ringpass/start'), ('Call Stop RingPass', 'ringpass/stop')]:
            button = make_button(title, lambda _checked=False, key=service: self.call(key), 'danger' if '/stop' in service else 'primary')
            body.addWidget(button)
            self.actions.append(button)
        self.response = QLabel('尚未呼叫服務')
        self.response.setWordWrap(True)
        self.response.setTextFormat(Qt.TextFormat.PlainText)
        body.addWidget(self.response)
        layout.addWidget(card)
        layout.addStretch()
        self.client.state_changed.connect(self.update_state)
        self.client.message.connect(self.show_message)
        window.video_widget.stop_requested.connect(lambda: self.call('locking/stop'))
        window.video_widget.box_selected.connect(lambda bbox: self.call('locking/start', {'bbox': bbox}))
        window.video_widget.point_selected.connect(lambda x, y: self.call('locking/select_yolo', {'x': x, 'y': y}))
        self.update_state('disconnected')

    def save_settings(self):
        self.settings.setValue('rosbridge/url', self.url.text().strip())
        for name, field in self.services.items():
            self.settings.setValue('rosbridge/' + name, field.text().strip())

    def toggle_connection(self):
        if self.client.state == 'disconnected':
            self.save_settings()
            self.client.connect_bridge(self.url.text())
        else:
            self.client.disconnect_bridge()

    def update_state(self, state):
        self.status.setText({'connected': '● 已連線', 'connecting': '● 連線中…', 'disconnected': '● 未連線'}[state])
        self.status.setStyleSheet('color: ' + ('#5ee2bc' if state == 'connected' else '#94a3b8'))
        self.connect_button.setText('連線 ROS2 Bridge' if state == 'disconnected' else '斷開連線' if state == 'connected' else '取消連線')
        self.url.setEnabled(state == 'disconnected')
        for button in self.actions:
            button.setEnabled(state == 'connected')
        self.sync_selection()

    def sync_selection(self, *_):
        active = self.client.state == 'connected' and self.window.sidebar_tabs.currentIndex() == 1
        self.window.video_widget.set_selection_modes(active and self.draw.isChecked(), active and self.yolo.isChecked())

    def call(self, key, args=None):
        service = self.services[key].text().strip()
        stop_service = self.services['locking/stop'].text().strip()
        if key in ('locking/start', 'locking/select_yolo'):
            self.locking.select(service, args, stop_service)
        elif key == 'locking/stop':
            self.locking.cancel(stop_service)
        else:
            self.client.call_service(service, args)

    def show_message(self, text):
        self.response.setText(text)
        self.window.log(text)
