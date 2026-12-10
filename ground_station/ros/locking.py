"""Serialize stop/start operations and keep only the latest user selection."""
from PyQt6.QtCore import QObject


class LockingControl(QObject):
    def __init__(self, client, parent=None):
        super().__init__(parent)
        self.client = client
        self.request_id = None
        self.phase = None
        self.latest = None
        self.stop_service = None
        self.cancel_pending = False
        client.service_finished.connect(self._finished)
        client.state_changed.connect(self._state_changed)

    def select(self, service, args, stop_service):
        self.latest = (service, args)
        self.stop_service = stop_service
        self.cancel_pending = False
        if self.request_id is None:
            self._stop()

    def cancel(self, stop_service):
        self.latest = None
        self.stop_service = stop_service
        self.cancel_pending = True
        if self.request_id is None:
            self._stop()

    def _stop(self):
        self.phase = 'stop'
        self.request_id = self.client.call_service(self.stop_service)
        if self.request_id is None:
            self._reset()

    def _finished(self, request_id, success):
        if request_id != self.request_id:
            return
        self.request_id = None
        if not success:
            # Unknown/failed operations must not trigger another target request.
            self._reset()
            return
        if self.phase == 'stop':
            if self.latest is None:
                self._reset()
                return
            service, args = self.latest
            self.latest = None
            self.phase = 'start'
            self.request_id = self.client.call_service(service, args)
            if self.request_id is None:
                self._reset()
        elif self.latest is not None or self.cancel_pending:
            self._stop()
        else:
            self._reset()

    def _state_changed(self, state):
        if state != 'connected':
            self._reset()

    def _reset(self):
        self.request_id = None
        self.phase = None
        self.latest = None
        self.cancel_pending = False
