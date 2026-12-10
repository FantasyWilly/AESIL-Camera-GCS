"""Build the main window layout; behavior remains in GroundStationWindow."""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QWidget, QLabel, QLineEdit, QVBoxLayout, QHBoxLayout, QGridLayout,
    QScrollArea, QTabWidget, QPlainTextEdit, QComboBox, QSpinBox, QCheckBox, QPushButton,
)
from ground_station.ui.video_display import VideoDisplay
from ground_station.ui.rosbridge_panel import RosbridgePanel
from ground_station.camera_backends import BACKENDS


def build_window_layout(self):
    station = self.station
    root = QWidget()
    self.setCentralWidget(root)
    layout = QVBoxLayout(root)
    layout.setContentsMargins(18, 16, 18, 16)
    layout.setSpacing(14)
    heading = QHBoxLayout()
    title = QLabel("AESIL  /  地面控制站")
    title.setObjectName("title")
    heading.addWidget(title)
    heading.addStretch()
    subtitle = QLabel("影像監看  ·  手動操作 + Xbox")
    subtitle.setObjectName("muted")
    heading.addWidget(subtitle)
    layout.addLayout(heading)
    content = QHBoxLayout()
    content.setSpacing(16)
    layout.addLayout(content, 1)

    left = QVBoxLayout()
    video_card, video_layout = self.card("即時影像")
    stream_row = QHBoxLayout()
    self.url_edit = QLineEdit(station.config.camera_url)
    self.url_edit.setPlaceholderText("rtsp://...")
    stream_row.addWidget(self.url_edit, 1)
    self.play_video_btn = self.button("播放", self.start_video_stream, "primary")
    self.stop_video_btn = self.button("停止", self.stop_video_stream)
    self.stop_video_btn.setEnabled(False)
    stream_row.addWidget(self.play_video_btn)
    stream_row.addWidget(self.stop_video_btn)
    video_layout.addLayout(stream_row)
    self.video_widget = VideoDisplay("影像尚未播放\n\n輸入 RTSP 位址後點選「播放」")
    self.video_widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
    self.video_widget.setMinimumSize(400, 280)
    self.video_widget.setStyleSheet("background: #090f1b; color: #8498b2; border-radius: 8px;")
    video_layout.addWidget(self.video_widget, 1)
    left.addWidget(video_card, 1)
    log_card, log_layout = self.card("事件紀錄")
    self.log_edit = QPlainTextEdit()
    self.log_edit.setReadOnly(True)
    self.log_edit.setMaximumBlockCount(300)
    self.log_edit.setMaximumHeight(140)
    log_layout.addWidget(self.log_edit)
    left.addWidget(log_card)
    content.addLayout(left, 1)

    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    self.sidebar_tabs = QTabWidget()
    self.sidebar_tabs.setFixedWidth(390)
    self.sidebar_tabs.setStyleSheet("QTabWidget::pane { border: none; } QTabBar::tab { padding: 12px 22px; background: #192538; color: #94a3b8; } QTabBar::tab:selected { color: #5ee2bc; border-bottom: 2px solid #5ee2bc; }")
    side = QWidget()
    right = QVBoxLayout(side)
    right.setContentsMargins(0, 0, 8, 0)
    right.setSpacing(12)
    scroll.setWidget(side)
    self.sidebar_tabs.addTab(scroll, "雲台控制")
    content.addWidget(self.sidebar_tabs)

    gcu_card, gcu_layout = self.card("01  /  GCU 連線")
    self.camera_combo = QComboBox()
    self.camera_combo.addItem("KTG 相機", "ktg")
    self.camera_combo.addItem("XF 相機", "xf")
    self.camera_combo.addItem("DT 相機", "dt")
    self.camera_combo.setCurrentIndex(self.camera_combo.findData(self._camera_type))
    gcu_layout.addWidget(self.camera_combo)
    self.profile_defaults_btn = self.button("套用此相機預設值", self.apply_camera_defaults)
    gcu_layout.addWidget(self.profile_defaults_btn)
    self.gcu_status = QLabel("● 未連線")
    gcu_layout.addWidget(self.gcu_status)
    address = QHBoxLayout()
    self.ip_edit = QLineEdit(station.config.device_ip)
    self.ip_edit.setPlaceholderText("GCU IP")
    self.ip_edit.setAccessibleName("GCU IP")
    self.port_edit = QLineEdit(str(station.config.device_port))
    self.port_edit.setFixedWidth(78)
    self.port_edit.setAccessibleName("GCU Port")
    address.addWidget(self.ip_edit, 1)
    address.addWidget(self.port_edit)
    gcu_layout.addLayout(address)
    row = QHBoxLayout()
    self.connect_btn = self.button("連線 GCU", self.connect_station, "primary")
    self.disconnect_btn = self.button("斷線", self.disconnect_station, "danger")
    row.addWidget(self.connect_btn)
    row.addWidget(self.disconnect_btn)
    gcu_layout.addLayout(row)
    self.keepalive_label = QLabel("KeepAlive 隨 GCU 連線自動啟用")
    self.keepalive_label.setObjectName("muted")
    gcu_layout.addWidget(self.keepalive_label)
    right.addWidget(gcu_card)

    xbox_card, xbox_layout = self.card("02  /  Xbox 控制器")
    self.xbox_status = QLabel("● 尚未偵測")
    self.xbox_status.setWordWrap(True)
    xbox_layout.addWidget(self.xbox_status)
    row = QHBoxLayout()
    self.xbox_connect_btn = self.button("連線 Xbox", self.connect_xbox, "primary")
    self.xbox_disconnect_btn = self.button("斷線", self.disconnect_xbox, "danger")
    self.xbox_disconnect_btn.setEnabled(False)
    row.addWidget(self.xbox_connect_btn)
    row.addWidget(self.xbox_disconnect_btn)
    xbox_layout.addLayout(row)
    self.xbox_hint = QLabel("可先連線 Xbox，再連線 GCU。\n方向鍵：雲台　LT / RT：變焦\nA：向下　B / X：追蹤 / 停止　Y：回中\nLB / RB：控制量　選單：跟隨　返回：聚焦")
    self.xbox_hint.setObjectName("muted")
    self.xbox_hint.setWordWrap(True)
    xbox_layout.addWidget(self.xbox_hint)
    right.addWidget(xbox_card)

    manual_card, manual_layout = self.card("03  /  手動控制")
    hint = QLabel("連線 GCU 後可用，無須切換 Xbox 模式")
    hint.setObjectName("muted")
    manual_layout.addWidget(hint)
    self.crosshair_box = QCheckBox("顯示影像十字準心")
    self.crosshair_box.setToolTip("在影像中央疊加準心，不改動相機影像或傳送控制指令")
    self.crosshair_box.toggled.connect(self.video_widget.set_crosshair)
    manual_layout.addWidget(self.crosshair_box)
    self.manual_controls = QWidget()
    self.manual_controls.setObjectName("manualControls")
    self.manual_controls.setStyleSheet("QWidget#manualControls { background: transparent; }")
    controls = QVBoxLayout(self.manual_controls)
    controls.setContentsMargins(0, 0, 0, 0)
    controls.setSpacing(6)
    speed_row = QHBoxLayout()
    speed_row.addWidget(QLabel("手動控制量等級"))
    self.speed_spin = QSpinBox()
    self.speed_spin.setRange(station.config.gimbal_speed_min, station.config.gimbal_speed_max)
    self.speed_spin.setValue(station.config.gimbal_speed_default)
    speed_row.addWidget(self.speed_spin)
    controls.addLayout(speed_row)
    directions = QGridLayout()
    for label, yaw, pitch, row, col in [
        ("↑", 0, 1, 0, 1), ("←", -1, 0, 1, 0),
        ("→", 1, 0, 1, 2), ("↓", 0, -1, 2, 1),
    ]:
        button = QPushButton(label)
        button.pressed.connect(lambda y=yaw, p=pitch: self.manual_move(y, p))
        directions.addWidget(button, row, col)
    self.motion_stop_btn = self.button("停止變焦", station.stop_motion, "danger")
    directions.addWidget(self.motion_stop_btn, 1, 1)
    controls.addLayout(directions)
    zoom_row = QHBoxLayout()
    for label, code in [("− 縮小", 2), ("＋ 放大", 1)]:
        button = QPushButton(label)
        button.pressed.connect(lambda c=code: self.send("zoom", c))
        button.released.connect(lambda: self.send("zoom", 3))
        zoom_row.addWidget(button)
    controls.addLayout(zoom_row)
    actions = QGridLayout()
    self.action_buttons = {}
    for index, (label, command, args) in enumerate([
        ("回中", "reset", ()),
        ("向下", "down", ()),
        ("跟隨", "follow", ()),
        ("停止跟隨", "follow_off", ()),
        ("自動聚焦", "focus", (4,)),
        ("開始追蹤", "track_start", (4096, 4096, 20, 20)),
        ("停止追蹤", "track_stop", ()),
        ("雷射 ON", "laser", (1,)),
        ("雷射 OFF", "laser", (0,)),
        ("XF 校準", "calibrate", ()),
        ("XF 鎖定", "lock", ()),
        ("OSD ON", "osd", (1,)),
        ("OSD OFF", "osd", (0,)),
    ]):
        button = self.button(label, lambda checked=False, c=command, a=args, text=label:
                             self.send_action(text, c, *a))
        actions.addWidget(button, index // 2, index % 2)
        self.action_buttons[button] = command
    controls.addLayout(actions)
    manual_layout.addWidget(self.manual_controls)
    right.addWidget(manual_card)

    telemetry_card, telemetry_layout = self.card("04  /  雲台資訊")
    self.telemetry_status = QLabel("● GCU 未連線")
    self.telemetry_status.setObjectName("muted")
    telemetry_layout.addWidget(self.telemetry_status)
    telemetry_grid = QGridLayout()
    self.telemetry_values = {}
    for index, (key, title) in enumerate([
        ("roll", "Roll / 橫滾"), ("yaw", "Yaw / 航向"),
        ("pitch", "Pitch / 俯仰"), ("zoom", "相機變焦倍數"),
    ]):
        telemetry_grid.addWidget(QLabel(title), index, 0)
        value = QLabel("—")
        value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        value.setStyleSheet("color: #5ee2bc; font-size: 14pt; font-weight: 600;")
        self.telemetry_values[key] = value
        telemetry_grid.addWidget(value, index, 1)
    telemetry_layout.addLayout(telemetry_grid)
    right.addWidget(telemetry_card)
    right.addStretch()

    self.rosbridge_panel = RosbridgePanel(self)
    ros_scroll = QScrollArea()
    ros_scroll.setWidgetResizable(True)
    ros_scroll.setWidget(self.rosbridge_panel)
    self.sidebar_tabs.addTab(ros_scroll, "ROS2 Bridge")
    self.sidebar_tabs.currentChanged.connect(self.rosbridge_panel.sync_selection)

