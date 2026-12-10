"""Input adapters for the ground station package."""

import enum
import threading
import time
from typing import Dict, Optional

import pygame



class ControlMode(enum.Enum):
    XBOX = "xbox"
    KEYBOARD = "keyboard"


class InputAdapter:
    def __init__(self, controller, config, dispatch=None):
        self.dispatch = dispatch
        self.controller = controller
        self.config = config
        self.running = False
        self.thread: Optional[threading.Thread] = None

    def _send(self, action, *args):
        if self.dispatch is not None:
            return self.dispatch(action, *args)
        if self.controller is not None:
            return self.controller.execute(action, *args)

    def start(self):
        self.running = True
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def stop(self):
        self.running = False
        if self.thread is not None and self.thread.is_alive():
            self.thread.join(timeout=0.3)

    def _loop(self):
        raise NotImplementedError


class KeyboardInputAdapter(InputAdapter):
    def __init__(self, controller, config, dispatch=None):
        super().__init__(controller, config, dispatch=dispatch)
        self.gimbal_speed = config.gimbal_speed_default
        self.last_press = set()
        self._direction = (0, 0)

    def _loop(self):
        while self.running:
            try:
                pressed = pygame.key.get_pressed()
                yaw = 0.0
                pitch = 0.0

                if pressed[pygame.K_a]:
                    yaw = -self.gimbal_speed
                elif pressed[pygame.K_d]:
                    yaw = self.gimbal_speed

                if pressed[pygame.K_w]:
                    pitch = self.gimbal_speed
                elif pressed[pygame.K_s]:
                    pitch = -self.gimbal_speed

                if pressed[pygame.K_q]:
                    self._send("zoom", 1)
                elif pressed[pygame.K_e]:
                    self._send("zoom", 2)
                else:
                    self._send("zoom", 3)

                if pressed[pygame.K_r]:
                    self._send("reset")
                if pressed[pygame.K_f]:
                    self._send("follow")
                if pressed[pygame.K_l]:
                    self._send("laser", 1)
                elif pressed[pygame.K_k]:
                    self._send("laser", 0)
                if pressed[pygame.K_x]:
                    self._send("down")
                if pressed[pygame.K_p]:
                    self._send("track_start", 4096, 4096, 20, 20)
                if pressed[pygame.K_o]:
                    self._send("track_stop")

                direction = (bool(yaw) and (1 if yaw > 0 else -1),
                             bool(pitch) and (1 if pitch > 0 else -1))
                if direction != self._direction and direction != (0, 0):
                    self._send("gimbal", yaw, pitch)
                self._direction = direction

                if pressed[pygame.K_z]:
                    self.gimbal_speed = max(self.config.gimbal_speed_min, self.gimbal_speed - 1)
                elif pressed[pygame.K_c]:
                    self.gimbal_speed = min(self.config.gimbal_speed_max, self.gimbal_speed + 1)

                time.sleep(0.05)
            except Exception:
                time.sleep(0.1)


class XboxInputAdapter(InputAdapter):
    """Xbox device lifecycle; poll() is called by the Qt GUI timer.

    Device detection is independent of the GCU connection. Only input changes
    emit commands, so an idle controller never cancels manual controls.
    """

    def __init__(self, controller, config, dispatch=None):
        super().__init__(controller, config, dispatch=dispatch)
        self.dispatch = dispatch
        self.joystick = None
        self.instance_id = None
        self.name = ""
        self.laser_enabled = False
        self.gimbal_speed = config.gimbal_speed_default
        self._hat = (0, 0)
        self._zoom = 3

    @staticmethod
    def detect():
        pygame.display.init()
        pygame.joystick.init()
        pygame.event.pump()
        return pygame.joystick.get_count()

    def start(self):
        if self.running:
            return
        if not self.detect():
            raise RuntimeError("未偵測到 Xbox 控制器，請確認 USB 或藍牙連線")
        joystick = pygame.joystick.Joystick(0)
        try:
            joystick.init()
            self.instance_id = joystick.get_instance_id()
            self.name = joystick.get_name()
            pygame.event.clear()
            self.joystick = joystick
            self.running = True
        except Exception:
            joystick.quit()
            raise

    def _send(self, command, *args):
        if self.dispatch is not None:
            self.dispatch(command, *args)
        elif self.controller is not None:
            self.controller.execute(command, *args)

    def stop(self):
        try:
            if self.running:
                self._send("zoom", 3)
        finally:
            self.running = False
            if self.joystick is not None:
                self.joystick.quit()
                self.joystick = None
            self._hat = (0, 0)
            self._zoom = 3

    def poll(self):
        if not self.running:
            return
        for event in pygame.event.get():
            if (event.type == pygame.JOYDEVICEREMOVED
                    and event.instance_id == self.instance_id):
                self.stop()
                raise RuntimeError("Xbox 控制器已拔除或失去連線")
            if getattr(event, "instance_id", None) != self.instance_id:
                continue
            if event.type == pygame.JOYBUTTONDOWN:
                self._handle_button_press(event.button)
        hat = self.joystick.get_hat(0) if self.joystick.get_numhats() else (0, 0)
        changed = hat != self._hat
        self._hat = hat
        # One command per direction press/change; release sends nothing.
        output = (hat[0] * self.gimbal_speed,
                  hat[1] * self.gimbal_speed)
        if changed and hat != (0, 0):
            self._send("gimbal", *output)
        axes = self.joystick.get_numaxes()
        rt = axes > 5 and self.joystick.get_axis(5) > 0.5
        lt = axes > 4 and self.joystick.get_axis(4) > 0.5
        zoom = 1 if rt and not lt else 2 if lt and not rt else 3
        if zoom != self._zoom:
            self._zoom = zoom
            self._send("zoom", zoom)

    def _handle_button_press(self, button):
        actions = {
            0: ("down", ()),
            1: ("track_start", (4096, 4096, 20, 20)),
            2: ("track_stop", ()),
            3: ("reset", ()),
            6: ("focus", (4,)),
            7: ("follow", ()),
        }
        if button in actions:
            command, args = actions[button]
            self._send(command, *args)
        elif button in (4, 5):
            self.gimbal_speed = max(self.config.gimbal_speed_min,
                min(self.config.gimbal_speed_max,
                    self.gimbal_speed + (1 if button == 5 else -1)))
        elif button == 11:
            self.laser_enabled = not self.laser_enabled
            self._send("laser", int(self.laser_enabled))


MODE_REGISTRY: Dict[ControlMode, type[InputAdapter]] = {
    ControlMode.XBOX: XboxInputAdapter,
    ControlMode.KEYBOARD: KeyboardInputAdapter,
}
