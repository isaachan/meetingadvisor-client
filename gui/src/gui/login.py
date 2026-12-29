"""Device-flow login state machine (framework-free; the Qt layer drives ticks).

States: begin() -> awaiting_scan; tick() returns one of
  awaiting_scan | binding_conflict | completed (terminal, carries
  device_token+user) | expired (terminal: refresh the login link)
  | unavailable (transient: keep ticking).
"""
import platform
import socket

from .api import ApiError, NetworkError

TRANSIENT_CODES = ('auth_unavailable',)
EXPIRED_CODES = ('expired', 'unknown_device')
DEFAULT_DEVICE_NAME = '电脑'
MAX_DEVICE_NAME_LENGTH = 64


def default_device_name():
    try:
        raw = socket.gethostname() or platform.node() or ''
    except OSError:
        raw = ''
    name = ' '.join(raw.split()).strip()
    if not name:
        return DEFAULT_DEVICE_NAME
    return name[:MAX_DEVICE_NAME_LENGTH]


def normalize_bound_device(raw):
    if not isinstance(raw, dict):
        raw = {}
    name = raw.get('name')
    if not isinstance(name, str) or not name.strip():
        name = None
    return {'name': name, 'bound_at': raw.get('bound_at')}


class LoginFlow:
    def __init__(self, client, *, device_name=None):
        self.client = client
        self.device_name = device_name or default_device_name()
        self._device_code = None
        self._conflict = None

    @property
    def in_progress(self):
        return self._device_code is not None

    @property
    def awaiting_action(self):
        return self._conflict is not None

    def begin(self):
        """Request a fresh link login; returns {login_url, device_code, expires_at}."""
        result = self.client.login_start(self.device_name)
        device_code = result.get('device_code')
        if not isinstance(device_code, str) or not device_code:
            raise NetworkError('login/start reply missing device_code')
        self._device_code = device_code
        self._conflict = None
        return result

    def tick(self):
        """Advance the login; returns an event dict (see module docstring)."""
        if self._device_code is None:
            raise RuntimeError('call begin() before tick()')
        if self._conflict is not None:
            return {'state': 'binding_conflict',
                    'bound_device': dict(self._conflict)}
        try:
            result = self.client.login_poll(self._device_code)
        except NetworkError:
            return {'state': 'unavailable'}
        except ApiError as exc:
            return self._handle_auth_error(exc)
        return self._handle_result(result)

    def replace(self):
        """Confirm replacing the currently bound device using the same login."""
        if self._device_code is None or self._conflict is None:
            raise RuntimeError('no binding conflict to replace')
        try:
            result = self.client.login_replace(self._device_code)
        except NetworkError:
            return {'state': 'replace_failed'}
        except ApiError as exc:
            if exc.code in ('upgrade_required', *EXPIRED_CODES):
                return self._handle_auth_error(exc)
            return {'state': 'replace_failed'}
        return self._handle_result(result)

    def cancel(self):
        """Stop polling and forget the login; the server binding is unchanged."""
        self._device_code = None
        self._conflict = None

    def _handle_auth_error(self, exc):
        if exc.code == 'upgrade_required':
            self._device_code = None
            self._conflict = None
            return {'state': 'upgrade_required',
                    'min_supported': exc.min_supported}
        if exc.code in EXPIRED_CODES:
            self._device_code = None
            self._conflict = None
            return {'state': 'expired'}
        if exc.code in TRANSIENT_CODES:
            return {'state': 'unavailable'}
        raise exc

    def _handle_result(self, result):
        status = result.get('status')
        if status == 'completed':
            self._device_code = None
            self._conflict = None
            token = result.get('device_token')
            if not isinstance(token, str) or not token:
                return {'state': 'expired'}
            return {'state': 'completed', 'device_token': token,
                    'user': result.get('user') or {}}
        if status == 'binding_conflict':
            self._conflict = normalize_bound_device(result.get('bound_device'))
            return {'state': 'binding_conflict',
                    'bound_device': dict(self._conflict)}
        return {'state': 'awaiting_scan'}
