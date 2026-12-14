"""Query and request microphone access inside the main application process."""
import ctypes
import logging

from .paths import helper_path

LOG = logging.getLogger(__name__)
STATES = {0: 'not_determined', 1: 'restricted', 2: 'denied', 3: 'granted'}


class MicrophonePermission:
    def __init__(self, *, loader=None):
        self._loader = loader or (lambda: ctypes.CDLL(str(helper_path('libmonterey_permissions.dylib'))))
        self._api = None

    def _library(self):
        if self._api is None:
            api = self._loader()
            api.monterey_microphone_status.argtypes = []
            api.monterey_microphone_status.restype = ctypes.c_int32
            api.monterey_microphone_request.argtypes = []
            api.monterey_microphone_request.restype = None
            self._api = api
        return self._api

    def status(self):
        try:
            return STATES.get(self._library().monterey_microphone_status(), 'unavailable')
        except (OSError, RuntimeError, AttributeError):
            LOG.debug('microphone permission component unavailable', exc_info=True)
            return 'unavailable'

    def request(self):
        """Call from the GUI thread on a user action; never wait for the TCC dialog."""
        if self.status() == 'not_determined':
            try:
                self._library().monterey_microphone_request()
            except (OSError, RuntimeError, AttributeError):
                LOG.exception('cannot request microphone permission')
                return 'unavailable'
        return self.status()
