"""Camera connection lifecycle and input arbitration, independent of the window."""
import sys
import threading
from dataclasses import replace
from typing import Callable, Dict, Optional
from ground_station.camera_backends.base import CameraBackend
from ground_station.camera_backends import BACKENDS, create_backend
from ground_station.core.config import DEFAULT_CONFIG
from ground_station.core.inputs import ControlMode, InputAdapter, MODE_REGISTRY, XboxInputAdapter
from ground_station.video.stream import CameraStreamController


class GroundStation:
    def __init__(self, config=None, default_mode: ControlMode = ControlMode.KEYBOARD):
        self.config = config or DEFAULT_CONFIG
        self.default_mode = default_mode
        self.controller: Optional[CameraBackend] = None
        self.current_mode = default_mode
        self._mode_handlers: Dict[ControlMode, Callable[[], str]] = {}
        self.stop_event = threading.Event()
        self.loop_thread: Optional[threading.Thread] = None
        self.input_adapter: Optional[InputAdapter] = None
        self.video_stream = CameraStreamController(
            self.config.camera_url,
            use_gstreamer=self.config.use_gstreamer,
            pipeline=self.config.gstreamer_pipeline,
            open_timeout_ms=self.config.video_open_timeout_ms,
            read_timeout_ms=self.config.video_read_timeout_ms,
        )
        self.connected = False
        self.link_error = None
        self.xbox_adapter = None
        self._owners = {}

    def register_mode(self, mode: ControlMode, handler: Callable[[], str]):
        self._mode_handlers[mode] = handler

    def select_camera(self, camera_type):
        if camera_type not in BACKENDS:
            raise ValueError("未知相機類型")
        if self.connected or self.controller is not None or self.video_stream.running:
            raise ValueError("請先斷開 GCU 並停止影像，再切換相機")
        self.config = replace(self.config, camera_type=camera_type)
        self._owners.clear()
        self.link_error = None

    def select_mode(self, mode: ControlMode):
        self.current_mode = mode
        if mode in self._mode_handlers:
            return self._mode_handlers[mode]()
        return None

    def start_background_loop(self):
        if self.controller is None:
            return
        self.stop_event = threading.Event()
        self.loop_thread = threading.Thread(
            target=self.controller.run,
            args=(self.stop_event,),
            daemon=True,
        )
        self.loop_thread.start()

    def stop_background_loop(self):
        self.stop_event.set()
        if self.loop_thread is not None and self.loop_thread.is_alive():
            self.loop_thread.join(timeout=0.5)

    def connect(self):
        if self.controller is not None:
            return
        controller = create_backend(self.config)
        try:
            controller.connect()
        except Exception:
            controller.disconnect()
            raise
        self.controller = controller
        self.link_error = None
        self.connected = True
        self.start_background_loop()

    def disconnect(self, notify=True):
        try:
            if notify and self.controller is not None and self.loop_thread is not None and self.loop_thread.is_alive():
                self.controller.finish()
        except OSError as exc:
            self.link_error = str(exc)
        finally:
            self.stop_event.set()
            self.connected = False
            self._owners.clear()
            controller, self.controller = self.controller, None
            try:
                if controller is not None:
                    controller.disconnect()
            finally:
                self.stop_input_adapter()
                self.stop_background_loop()

    def check_link(self):
        if self.connected and self.controller is not None:
            error = self.controller.get_link_error()
            if error:
                self.link_error = error
                self.disconnect(notify=False)
        return self.link_error

    def start_input_adapter(self, mode: ControlMode):
        if mode == ControlMode.XBOX:
            self.connect_xbox()
            return
        if self.controller is None:
            return
        if self.input_adapter is not None:
            self.input_adapter.stop()
            self.input_adapter = None

        adapter_cls = MODE_REGISTRY.get(mode)
        if adapter_cls is None:
            return

        self.input_adapter = adapter_cls(None, self.config,
            dispatch=lambda command, *args: self.dispatch("manual", command, *args))
        try:
            self.input_adapter.start()
        except RuntimeError as exc:
            self.input_adapter = None
            raise RuntimeError(str(exc)) from exc

    def stop_input_adapter(self):
        if self.input_adapter is not None:
            self.input_adapter.stop()
            self.input_adapter = None

    def connect_xbox(self):
        if self.xbox_adapter is not None:
            return
        adapter = XboxInputAdapter(None, self.config,
            dispatch=lambda command, *args: self.dispatch("xbox", command, *args))
        adapter.start()
        self.xbox_adapter = adapter

    def disconnect_xbox(self):
        if self.xbox_adapter is not None:
            try:
                self.xbox_adapter.stop()
            finally:
                self.xbox_adapter = None

    def dispatch(self, source, command, *args):
        self.check_link()
        if not self.connected or self.controller is None:
            return False
        if command not in BACKENDS[self.config.camera_type].capabilities:
            return False
        channel = None
        if command == "zoom":
            channel, stopping = "zoom", args == (3,)
        if channel:
            owner = self._owners.get(channel)
            if stopping and owner != source:
                return False
            if not stopping and source == "xbox" and owner == "manual":
                return False
            self._owners[channel] = None if stopping else source
        if command == "gimbal":
            print(f"[GIMBAL input] source={source} yaw={args[0]} pitch={args[1]} "
                  "action=single")
        try:
            self.controller.execute(command, *args)
        except ValueError as exc:
            print(f"[INPUT] {exc}")
            return False
        except OSError as exc:
            self.link_error = str(exc)
            self.disconnect(notify=False)
            return False
        return True

    def stop_motion(self):
        self.check_link()
        if self.connected and self.controller is not None:
            try:
                self.controller.execute("zoom", 3)
            except OSError as exc:
                self.link_error = str(exc)
                self.disconnect(notify=False)
        self._owners.clear()

    def run(self):
        from PyQt6.QtWidgets import QApplication
        from ground_station.ui.window import GroundStationWindow

        app = QApplication.instance() or QApplication(sys.argv)
        window = GroundStationWindow(self)
        window.show()
        app.exec()


