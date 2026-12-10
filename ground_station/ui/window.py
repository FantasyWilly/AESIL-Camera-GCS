"""Main window behavior and coordination of independently connected subsystems."""
import time
from dataclasses import replace
from datetime import datetime
from PyQt6.QtCore import QEvent, QSettings, QTimer, Qt
from PyQt6.QtGui import QImage, QPixmap
from PyQt6.QtWidgets import QMainWindow, QMessageBox
from ground_station.core.controller import GroundStation
from ground_station.camera_backends import BACKENDS
from ground_station.core.inputs import XboxInputAdapter
from ground_station.ui.layout import build_window_layout
from ground_station.ui.theme import STYLESHEET
from .widgets import make_card, make_button


class GroundStationWindow(QMainWindow):
    def __init__(self, station: GroundStation, settings=None):
        super().__init__()
        self.station = station
        self.settings = settings if settings is not None else QSettings("AESIL", "GroundStation")
        self._camera_type = station.config.camera_type
        self._profile_defaults = {
            "ktg": (station.config.device_ip, str(station.config.device_port), station.config.camera_url),
            "xf": (station.config.xf_device_ip, str(station.config.xf_device_port), station.config.xf_camera_url),
            "dt": (station.config.dt_device_ip, str(station.config.dt_device_port), station.config.dt_camera_url),
        }
        self._last_xbox_status = ""
        self._video_received_frame = False
        self.setWindowTitle("AESIL · Camera Ground Station")
        self.resize(1360, 900)
        self.setMinimumSize(980, 650)
        self.setStyleSheet(STYLESHEET)
        build_window_layout(self)

        self.video_timer = QTimer(self)
        self.video_timer.timeout.connect(self.refresh_video)
        self.xbox_timer = QTimer(self)
        self.xbox_timer.timeout.connect(self.poll_xbox)
        self.xbox_timer.start(50)
        self.detect_timer = QTimer(self)
        self.detect_timer.timeout.connect(self.detect_xbox)
        self.detect_timer.start(1000)
        self.telemetry_timer = QTimer(self)
        self.telemetry_timer.timeout.connect(self.refresh_telemetry)
        self.telemetry_timer.start(200)
        self.link_timer = QTimer(self)
        self.link_timer.timeout.connect(self.refresh_link)
        self.link_timer.start(200)
        self._reported_link_error = None
        self._load_camera_profile()
        self.camera_combo.currentIndexChanged.connect(self.on_camera_change)
        self.update_connection_ui()
        self.detect_xbox()
        self.log("地面站已啟動；GCU、Xbox 與影像可分別連線")

    card = staticmethod(make_card)
    button = staticmethod(make_button)

    def log(self, message):
        self.log_edit.appendPlainText(f"{datetime.now():%H:%M:%S}  {message}")

    def update_connection_ui(self):
        connected = self.station.connected
        self.gcu_status.setText("● 已連線" if connected else "● 未連線")
        self.gcu_status.setStyleSheet(f"color: {'#5ee2bc' if connected else '#94a3b8'};")
        if self.station.link_error:
            self.gcu_status.setText("● GCU 通訊中斷，請重新連線")
            self.gcu_status.setStyleSheet("color: #fb7185;")
        self.connect_btn.setEnabled(not connected)
        self.disconnect_btn.setEnabled(connected)
        self.ip_edit.setEnabled(not connected)
        self.port_edit.setEnabled(not connected)
        self.manual_controls.setEnabled(connected)
        self.camera_combo.setEnabled(not connected and not self.station.video_stream.running)
        self.profile_defaults_btn.setEnabled(not connected and not self.station.video_stream.running)
        self.speed_spin.setToolTip(
            "DT 每次按方向鍵相對移動的角度（度）" if self._camera_type == "dt"
            else "相機方向控制量等級")
        capabilities = BACKENDS[self._camera_type].capabilities
        for button, action in self.action_buttons.items():
            button.setVisible(action in capabilities)
        if not connected:
            self.refresh_telemetry()

    def _save_camera_profile(self):
        prefix = f"cameras/{self._camera_type}/"
        for name, edit in (("ip", self.ip_edit), ("port", self.port_edit), ("rtsp", self.url_edit)):
            self.settings.setValue(prefix + name, edit.text().strip())
        self.settings.sync()

    def _load_camera_profile(self):
        prefix = f"cameras/{self._camera_type}/"
        defaults = self._profile_defaults[self._camera_type]
        for name, edit, default in zip(("ip", "port", "rtsp"),
                                      (self.ip_edit, self.port_edit, self.url_edit), defaults):
            edit.setText(str(self.settings.value(prefix + name, default)))

    def apply_camera_defaults(self):
        if self.station.connected or self.station.video_stream.running:
            return
        for edit, value in zip((self.ip_edit, self.port_edit, self.url_edit),
                               self._profile_defaults[self._camera_type]):
            edit.setText(value)
        self._save_camera_profile()
        self.log(f"已套用 {self._camera_type.upper()} 設定檔預設值")

    def on_camera_change(self, _index):
        kind = self.camera_combo.currentData()
        try:
            self.station.select_camera(kind)
        except ValueError as exc:
            self.camera_combo.blockSignals(True)
            self.camera_combo.setCurrentIndex(self.camera_combo.findData(self._camera_type))
            self.camera_combo.blockSignals(False)
            self.log(str(exc))
            return
        self._save_camera_profile()
        self._camera_type = kind
        self._load_camera_profile()
        self.video_widget.clear()
        self.video_widget.setText("影像尚未播放")
        self.update_connection_ui()
        self.log(f"已選擇 {kind.upper()} 相機；請確認 IP、Port 與 RTSP")

    def refresh_link(self):
        error = self.station.check_link()
        if error and error != self._reported_link_error:
            self.log(f"GCU 失聯：{error}；已清理舊連線，未重送操作指令")
            self._reported_link_error = error
        if not error:
            self._reported_link_error = None
        self.update_connection_ui()

    def refresh_telemetry(self):
        controller = self.station.controller
        snapshot = None
        if self.station.connected and controller is not None:
            snapshot = controller.get_telemetry()
            status = "● 等待回傳封包" if snapshot is None else "● 回傳資料接收中"
        else:
            status = "● GCU 未連線"
        if snapshot is not None:
            age = max(0, time.monotonic() - snapshot.received_at)
            if age > 3:
                status = f"● 回傳逾時（{age:.0f} 秒未更新）"
                snapshot = None
        self.telemetry_status.setText(status)
        for key, label in self.telemetry_values.items():
            if snapshot is None:
                label.setText("—")
            elif key == "zoom":
                label.setText(f"{snapshot.zoom:.1f} ×")
            else:
                label.setText(f"{getattr(snapshot, key):.2f}°")

    def connect_station(self):
        try:
            ip = self.ip_edit.text().strip()
            port = int(self.port_edit.text().strip())
            if not ip or not 1 <= port <= 65535:
                raise ValueError("請輸入有效的 IP / 主機名稱與 Port（1–65535）")
            self.station.config = replace(self.station.config, device_ip=ip, device_port=port,
                                          camera_url=self.url_edit.text().strip())
            self._save_camera_profile()
            self.station.connect()
            self.log(f"{self._camera_type.upper()} GCU 已連線：{ip}:{port}")
        except Exception as exc:
            self.log(f"GCU 連線失敗：{exc}")
            QMessageBox.warning(self, "GCU 連線失敗", str(exc))
        self.update_connection_ui()

    def disconnect_station(self):
        self.station.disconnect()
        self.update_connection_ui()
        self.log("GCU 已斷線；Xbox 偵測仍保持啟用")

    def set_xbox_status(self, message, connected=False):
        self.xbox_status.setText(message)
        self.xbox_status.setStyleSheet(f"color: {'#5ee2bc' if connected else '#94a3b8'};")
        self.xbox_connect_btn.setEnabled(not connected)
        self.xbox_disconnect_btn.setEnabled(connected)
        if message != self._last_xbox_status:
            self.log(message)
            self._last_xbox_status = message

    def detect_xbox(self):
        if self.station.xbox_adapter is not None:
            return
        try:
            count = XboxInputAdapter.detect()
            self.set_xbox_status(f"● 偵測到 {count} 個控制器，尚未連線" if count else "● 未偵測到控制器")
        except Exception as exc:
            self.set_xbox_status(f"● 偵測失敗：{exc}")

    def connect_xbox(self):
        try:
            self.station.connect_xbox()
            self.set_xbox_status(f"● 已連線：{self.station.xbox_adapter.name}", True)
        except Exception as exc:
            self.set_xbox_status(f"● Xbox 連線失敗：{exc}")

    def disconnect_xbox(self):
        self.station.disconnect_xbox()
        self.set_xbox_status("● Xbox 已斷線；手動控制仍可使用")

    def poll_xbox(self):
        adapter = self.station.xbox_adapter
        if adapter is None:
            return
        try:
            adapter.poll()
            self.xbox_status.setText(f"● 已連線：{adapter.name}\nXbox 控制量等級：{adapter.gimbal_speed}")
        except Exception as exc:
            self.station.disconnect_xbox()
            self.set_xbox_status(f"● Xbox 已中斷：{exc}")

    def send(self, command, *args):
        return self.station.dispatch("manual", command, *args)

    def send_action(self, label, command, *args):
        if self.send(command, *args):
            self.log(f"手動操作：{label}")

    def manual_move(self, yaw, pitch):
        speed = self.speed_spin.value()
        self.send("gimbal", yaw * speed, pitch * speed)

    def start_video_stream(self):
        if self.station.video_stream.running:
            return
        try:
            if not self.url_edit.text().strip():
                raise ValueError("請先輸入相機 RTSP 位址")
            self.station.video_stream.camera_url = self.url_edit.text().strip()
            self.station.video_stream.start()
            # Poll latest frames promptly; conversion happens only for new frames.
            interval_ms = max(1, min(16, round(1000 / self.station.config.video_fps)))
            self.video_timer.start(interval_ms)
            self.play_video_btn.setEnabled(False)
            self.stop_video_btn.setEnabled(True)
            self.url_edit.setEnabled(False)
            self._video_received_frame = False
            self.video_widget.clear()
            self.video_widget.setText("正在連接影像串流…")
            self.log("正在連接影像串流")
            self._save_camera_profile()
        except Exception as exc:
            self.video_failed(str(exc))
        self.update_connection_ui()

    def stop_video_stream(self):
        self.video_timer.stop()
        self.station.video_stream.stop()
        self.video_widget.clear()
        self.video_widget.setText("影像尚未播放\n\n輸入 RTSP 位址後點選「播放」")
        self.play_video_btn.setEnabled(True)
        self.stop_video_btn.setEnabled(False)
        self.url_edit.setEnabled(True)
        self.log("影像串流已停止")
        self.update_connection_ui()

    def refresh_video(self):
        try:
            frame = self.station.video_stream.read_frame()
        except Exception as exc:
            self.video_failed(str(exc))
            return
        self.video_widget.update_latency(self.station.video_stream.latency_text())
        if frame is None:
            return
        if not self._video_received_frame:
            self._video_received_frame = True
            self.log(f"影像串流已開始：{self.station.video_stream.receiver_name}")
        height, width, channels = frame.shape
        image = QImage(frame.data, width, height, frame.strides[0], QImage.Format.Format_BGR888)
        pixmap = QPixmap.fromImage(image)
        self.video_widget.frame_size = (width, height)
        self.video_widget.setPixmap(pixmap.scaled(
            self.video_widget.size(), Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation))

    def video_failed(self, message):
        self.video_timer.stop()
        self.station.video_stream.stop()
        self.video_widget.clear()
        self.video_widget.setText(message)
        self.play_video_btn.setEnabled(True)
        self.stop_video_btn.setEnabled(False)
        self.url_edit.setEnabled(True)
        self.update_connection_ui()
        self.log(f"影像警告：{message}")
        # A modeless warning keeps GCU/Xbox controls available.
        if hasattr(self, "video_warning"):
            self.video_warning.close()
            self.video_warning.deleteLater()
        self.video_warning = QMessageBox(self)
        self.video_warning.setIcon(QMessageBox.Icon.Warning)
        self.video_warning.setWindowTitle("影像連線警告")
        self.video_warning.setText(message)
        self.video_warning.setStandardButtons(QMessageBox.StandardButton.Ok)
        self.video_warning.setWindowModality(Qt.WindowModality.NonModal)
        self.video_warning.show()

    def closeEvent(self, event):
        self.rosbridge_panel.save_settings()
        self.rosbridge_panel.client.disconnect_bridge()
        self.link_timer.stop()
        self.telemetry_timer.stop()
        self.xbox_timer.stop()
        self.detect_timer.stop()
        self.video_timer.stop()
        for cleanup in (self.station.disconnect_xbox, self.station.disconnect,
                        self.station.video_stream.stop):
            try:
                cleanup()
            except Exception as exc:
                print(f"[CLOSE] {exc}")
        event.accept()

    def changeEvent(self, event):
        if event.type() == QEvent.Type.WindowDeactivate:
            self.send("zoom", 3)
        super().changeEvent(event)


