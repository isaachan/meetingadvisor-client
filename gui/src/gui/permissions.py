"""Live macOS permissions, queried and requested in the application process."""
import ctypes
import hashlib
import logging
from pathlib import Path
import subprocess
import sys
import tempfile
import threading

LOG = logging.getLogger(__name__)
KINDS = {'screen': 0, 'microphone': 1, 'accessibility': 2}
STATES = {0: 'not_determined', 1: 'restricted', 2: 'denied', 3: 'granted'}
LABELS = {'screen': '录屏与系统录音', 'microphone': '麦克风', 'accessibility': '辅助功能'}


def all_granted(snapshot):
    return all(snapshot.get(key) == 'granted' for key in KINDS)


def screen_permission_error(error):
    return 'SCStreamErrorDomain' in str(error) and 'Code=-3801' in str(error)


def library_path():
    if getattr(sys, 'frozen', False):
        return Path(getattr(sys, '_MEIPASS')) / 'libmeetingadvisor_permissions.dylib'
    source = Path(__file__).with_name('macos_permissions.swift')
    digest = hashlib.sha256(source.read_bytes()).hexdigest()[:12]
    directory = Path(tempfile.gettempdir()) / 'meetingadvisor-permissions'
    directory.mkdir(parents=True, exist_ok=True)
    binary = directory / f'permissions-{digest}.dylib'
    if not binary.is_file():
        temporary = binary.with_suffix('.tmp.dylib')
        subprocess.run(['xcrun', 'swiftc', '-O', '-emit-library',
                        '-target', 'arm64-apple-macosx15.0', str(source),
                        '-o', str(temporary)], check=True, capture_output=True, timeout=60)
        temporary.replace(binary)
    return binary


class MacPermissions:
    def __init__(self, *, loader=None):
        self._loader = loader or (lambda: ctypes.CDLL(str(library_path())))
        self._api = None
        self._lock = threading.Lock()

    def _library(self):
        with self._lock:
            if self._api is None:
                api = self._loader()
                api.meetingadvisor_permission_status.argtypes = [ctypes.c_int32]
                api.meetingadvisor_permission_status.restype = ctypes.c_int32
                api.meetingadvisor_permission_request.argtypes = [ctypes.c_int32]
                api.meetingadvisor_permission_request.restype = None
                self._api = api
            return self._api

    def snapshot(self):
        try:
            api = self._library()
            return {key: STATES.get(api.meetingadvisor_permission_status(kind), 'unavailable')
                    for key, kind in KINDS.items()}
        except (OSError, RuntimeError, AttributeError, subprocess.SubprocessError):
            LOG.exception('cannot query macOS permissions')
            return dict.fromkeys(KINDS, 'unavailable')

    def request(self, key):
        """GUI thread, explicit user action only; microphone completion is asynchronous."""
        if self.snapshot().get(key) == 'granted':
            return
        try:
            self._library().meetingadvisor_permission_request(KINDS[key])
        except (OSError, RuntimeError, AttributeError, subprocess.SubprocessError):
            LOG.exception('cannot request macOS permission kind=%s', key)


def default_permissions():
    return MacPermissions() if sys.platform == 'darwin' else None
