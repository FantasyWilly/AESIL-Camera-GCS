"""Continuous DT telemetry receiver. F0 is unsolicited at 10 Hz.

Unlike KTG, the ICD defines no status-query packet: do not send a guessed
heartbeat. One background thread owns reads; foreground commands own writes.
"""
import threading

from camera_lib.dt.communication import CameraError


def loop_in_background(controller, stop_event):
    try:
        while not stop_event.is_set():
            try:
                status = controller.receive_status()
                controller.publish_status(status)
            except CameraError as exc:
                if not stop_event.is_set():
                    controller.link_error = str(exc)
                break
    finally:
        with controller._state_lock:
            controller._state_lock.notify_all()


def start_background(controller):
    controller.connect()
    if controller._background:
        raise RuntimeError("DT telemetry loop is already running")
    controller._background = True
    stop_event = threading.Event()
    worker = threading.Thread(target=loop_in_background,
                              args=(controller, stop_event), daemon=True)
    worker.start()
    return stop_event, worker


def stop_background(controller, stop_event, worker):
    stop_event.set()
    # Let the socket timeout end the receiver before releasing the socket.
    worker.join(controller.timeout + 0.2)
    controller.close()
    controller._background = False
