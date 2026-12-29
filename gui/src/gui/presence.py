"""Serial /gui/presence reporter with heartbeats, backoff and freshness."""
import logging
import re
import threading
import time

from .api import ApiError, NetworkError

LOG = logging.getLogger(__name__)

STATES = ('joined', 'left', 'unknown')
HEARTBEAT_SECONDS = 5.0
FRESHNESS_SECONDS = 15.0
BACKOFF_BASE = 1.0
BACKOFF_MAX = 60.0
MEETING_ID = re.compile(r'^[0-9]{1,64}$')


def normalize_state(state, meeting_id):
    if state not in STATES:
        return 'unknown', None
    if state != 'joined':
        return state, None
    if not isinstance(meeting_id, str) or not MEETING_ID.fullmatch(meeting_id):
        return 'unknown', None
    return state, meeting_id


class PresenceReporter:
    def __init__(self, *, clock=time.monotonic,
                 heartbeat=HEARTBEAT_SECONDS,
                 freshness=FRESHNESS_SECONDS,
                 backoff_base=BACKOFF_BASE,
                 backoff_max=BACKOFF_MAX):
        self.clock = clock
        self.heartbeat = heartbeat
        self.freshness = freshness
        self.backoff_base = backoff_base
        self.backoff_max = backoff_max
        self._lock = threading.Lock()
        self._client = None
        self._token = None
        self._desired = ('unknown', None)
        self._desired_version = 0
        self._attempted_version = -1
        self._last_success_at = None
        self._confirmed_key = None
        self._confirmed_version = -1
        self._notified_version = -1
        self._failures = 0
        self._next_attempt_at = 0.0
        self._in_flight = False

    def update(self, state, meeting_id):
        normalized = normalize_state(state, meeting_id)
        with self._lock:
            if normalized != self._desired:
                self._desired = normalized
                self._desired_version += 1
            return normalized

    def set_transport(self, client, token):
        with self._lock:
            self._client = client
            self._token = token
            self._desired_version += 1
            self._attempted_version = -1
            self._last_success_at = None
            self._confirmed_key = None
            self._confirmed_version = -1
            self._notified_version = -1
            self._failures = 0
            self._next_attempt_at = 0.0
            self._in_flight = False

    def clear(self):
        with self._lock:
            self._client = None
            self._token = None
            self._desired = ('unknown', None)
            self._desired_version += 1
            self._attempted_version = -1
            self._last_success_at = None
            self._confirmed_key = None
            self._confirmed_version = -1
            self._notified_version = -1
            self._failures = 0
            self._next_attempt_at = 0.0
            self._in_flight = False

    @property
    def desired(self):
        with self._lock:
            return self._desired

    @property
    def confirmed(self):
        with self._lock:
            return self._confirmed_key

    def is_confirmed(self, state, meeting_id, *, now=None):
        key = normalize_state(state, meeting_id)
        current = self.clock() if now is None else now
        with self._lock:
            return (self._confirmed_key == key and
                    self._last_success_at is not None and
                    current - self._last_success_at <= self.freshness)

    def _claim(self):
        with self._lock:
            if (self._client is None or self._token is None or
                    self._in_flight):
                return None
            now = self.clock()
            if self._attempted_version != self._desired_version:
                due = now >= self._next_attempt_at
            else:
                heartbeat_due = (self._last_success_at is None or
                                 now - self._last_success_at >= self.heartbeat)
                due = heartbeat_due and now >= self._next_attempt_at
            if not due:
                return None
            self._in_flight = True
            self._attempted_version = self._desired_version
            return (self._client, self._token, self._desired[0],
                    self._desired[1], self._desired_version)

    def tick(self):
        claimed = self._claim()
        if claimed is None:
            return None
        client, token, state, meeting_id, version = claimed
        try:
            result = client.presence(token, state, meeting_id)
        except ApiError as exc:
            with self._lock:
                if self._client is client and self._token == token:
                    self._in_flight = False
                    if exc.code == 'bad_token':
                        return {'state': 'bad_token'}
                    if exc.code == 'upgrade_required':
                        return {'state': 'upgrade_required',
                                'min_supported': exc.min_supported}
                    self._record_failure()
            LOG.warning('presence report rejected: %s', exc)
            return {'state': 'failed', 'code': exc.code}
        except NetworkError as exc:
            with self._lock:
                if self._client is client and self._token == token:
                    self._in_flight = False
                    self._record_failure()
            LOG.debug('presence report network failure: %s', exc)
            return {'state': 'failed', 'code': 'network'}
        except Exception:  # noqa: BLE001 - reporter must never crash the client
            with self._lock:
                if self._client is client and self._token == token:
                    self._in_flight = False
                    self._record_failure()
            LOG.exception('presence report failed')
            return {'state': 'failed', 'code': 'error'}
        now = self.clock()
        with self._lock:
            if self._client is not client or self._token != token:
                return None
            self._in_flight = False
            if not isinstance(result, dict) or result.get('ok') is not True:
                self._record_failure()
                return {'state': 'failed', 'code': 'bad_reply'}
            self._last_success_at = now
            self._confirmed_key = (state, meeting_id)
            self._confirmed_version = version
            changed = self._confirmed_version != self._notified_version
            self._notified_version = self._confirmed_version
            self._failures = 0
            self._next_attempt_at = 0.0
            return {'state': 'sent', 'confirmed': (state, meeting_id),
                    'confirmed_changed': changed}

    def _record_failure(self):
        self._failures += 1
        delay = min(self.backoff_max,
                    self.backoff_base * (2 ** min(self._failures - 1, 6)))
        self._next_attempt_at = self.clock() + delay
