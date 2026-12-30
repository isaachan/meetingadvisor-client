"""Serial /gui/presence reporter with heartbeats, backoff and freshness."""
import logging
import re
import threading
import time

from .api import ApiError, NetworkError
from .event_seq import next_event_seq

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

    def diagnostics(self, now=None):
        """Sanitised reporter facts for logs; never includes meeting ids."""
        current = self.clock() if now is None else now
        with self._lock:
            age = (None if self._last_success_at is None
                   else round(current - self._last_success_at, 1))
            return {'confirmed': self._confirmed_key[0] if self._confirmed_key else None,
                    'confirm_age_s': age, 'failures': self._failures,
                    'version': self._desired_version}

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
            outcome, retry = {'state': 'failed', 'code': exc.code}, None
            with self._lock:
                if self._client is client and self._token == token:
                    self._in_flight = False
                    if exc.code == 'bad_token':
                        outcome = {'state': 'bad_token'}
                    elif exc.code == 'upgrade_required':
                        outcome = {'state': 'upgrade_required',
                                   'min_supported': exc.min_supported}
                    else:
                        retry = self._record_failure()
            self._log_outcome(outcome, retry, status=exc.status)
            return outcome
        except NetworkError:
            outcome, retry = {'state': 'failed', 'code': 'network'}, None
            with self._lock:
                if self._client is client and self._token == token:
                    self._in_flight = False
                    retry = self._record_failure()
            self._log_outcome(outcome, retry)
            return outcome
        except Exception:  # noqa: BLE001 - reporter must never crash the client
            outcome, retry = {'state': 'failed', 'code': 'error'}, None
            with self._lock:
                if self._client is client and self._token == token:
                    self._in_flight = False
                    retry = self._record_failure()
            LOG.exception('presence report seq=%d result=failed code=error',
                          next_event_seq())
            return outcome
        now = self.clock()
        with self._lock:
            if self._client is not client or self._token != token:
                return None
            self._in_flight = False
            if not isinstance(result, dict) or result.get('ok') is not True:
                retry = self._record_failure()
                outcome = {'state': 'failed', 'code': 'bad_reply'}
            else:
                self._last_success_at = now
                self._confirmed_key = (state, meeting_id)
                self._confirmed_version = version
                changed = self._confirmed_version != self._notified_version
                self._notified_version = self._confirmed_version
                self._failures = 0
                self._next_attempt_at = 0.0
                outcome = {'state': 'sent', 'confirmed': (state, meeting_id),
                           'confirmed_changed': changed}
                retry = None
        self._log_outcome(outcome, retry)
        return outcome

    def _log_outcome(self, outcome, retry, status=None):
        seq = next_event_seq()
        facts = self.diagnostics()
        result = outcome['state']
        if result == 'sent':
            if outcome['confirmed_changed']:
                LOG.info('presence report seq=%d result=sent confirmed=%s version=%d',
                         seq, facts['confirmed'], facts['version'])
            else:
                LOG.debug('presence report seq=%d result=sent heartbeat=1 version=%d',
                          seq, facts['version'])
            return
        if result in ('bad_token', 'upgrade_required'):
            LOG.warning('presence report seq=%d result=%s min_supported=%s',
                        seq, result, outcome.get('min_supported'))
            return
        level = logging.INFO if outcome['code'] == 'network' else logging.WARNING
        LOG.log(level, 'presence report seq=%d result=failed code=%s status=%s '
                       'failures=%d retry_in_s=%s',
                seq, outcome['code'], status, facts['failures'], retry)

    def _record_failure(self):
        self._failures += 1
        delay = min(self.backoff_max,
                    self.backoff_base * (2 ** min(self._failures - 1, 6)))
        self._next_attempt_at = self.clock() + delay
        return delay
