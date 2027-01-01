"""Local ByteView meeting state from on-disk RTC SDK and FALCON logs.

Only complete log evidence is trusted. Both layers must agree on one open
cycle in the same room and RTC user, with matching success timestamps, before
the state is ``joined``. Missing, incomplete, conflicting or anomalous evidence
is ``unknown``. Raw log content and identifiers never leave the machine.
"""
import logging
import re
import threading
import time
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time as dt_time, timedelta
from pathlib import Path

from .event_seq import next_event_seq

LOG = logging.getLogger(__name__)

REVIEW_SECONDS = 3.0
POLL_INTERVAL = 0.5

RTC_HEADER = re.compile(
    rb"^(\d\d:\d\d:\d\d\.\d{3})\[RTCRoom\]\[I\]\[\d+\]\(rtc_room\.cc:\d+\): "
    rb"(OnSignalingJoinRoomAck|LeaveRoom): room_id:(\d+), user_id:(\d*), session_id:"
)
RTC_ACK = re.compile(rb"([a-f0-9]{32}), ack\.code:200,")
RTC_LEAVE = re.compile(rb"([a-f0-9]{32})$")

FALCON_PREFIX = re.compile(
    rb"^(\d\d:\d\d:\d\d\.\d{3}) - \d+ - \w - \[BYTEVIEW-BYTERTC\]: (.*)$"
)
FALCON_JOIN = re.compile(rb"JoinRoom roomID:(\d+) uid:(\d+)\s*$")
FALCON_SUCCESS = re.compile(
    rb"join-work-flow: onRoomStateChanged: onJoinChannelSuccess room_id: (\d+), uid: (\d+),"
)
FALCON_LEAVE_MARKERS = (
    b"join-work-flow:leaveRoom",
    b"entry auto RTCStreamManager::LeaveRoom(",
    b"CursorShareWrapper::onLeaveChannel",
)
FALCON_STATE_CHANGE = b"EventHandler::onRoomStateChange "
FALCON_UNRESOLVED_PREFIXES = (
    b"JoinRoom ",
    b"join-work-flow: onRoomStateChanged:",
    b"entry void falcon::MeetingLogic::DestroyRtc",
)
PARTIAL_STAMP = re.compile(rb"^\d\d:\d\d:\d\d\.\d{3}")

RTC_EVENT_PREFIX = (
    ('lit', b'[RTCRoom][I]['),
    ('dig', 1),
    ('lit', b'](rtc_room.cc:'),
    ('dig', 1),
    ('lit', b'): '),
    ('alt', (b'OnSignalingJoinRoomAck', b'LeaveRoom')),
    ('lit', b': room_id:'),
    ('dig', 1),
    ('lit', b', user_id:'),
    ('dig', 0),
    ('lit', b', session_id:'),
)
FALCON_EVENT_PREFIX = (
    ('lit', b' - '),
    ('dig', 1),
    ('lit', b' - '),
    ('word', None),
    ('lit', b' - [BYTEVIEW-BYTERTC]: '),
    ('alt', FALCON_LEAVE_MARKERS + (FALCON_STATE_CHANGE,) + FALCON_UNRESOLVED_PREFIXES),
)
_DIGITS = frozenset(b'0123456789')
_WORD = frozenset(b'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_')

_sdk_date = re.compile(r"^(\d{4}-\d\d-\d\d)_\d{6}_rtclog\.log$")
_falcon_date = re.compile(r"^byteview-PCSDK-FALCON_(\d{4}-\d\d-\d\d)\.log$")


@dataclass(frozen=True)
class _RtcEvent:
    at: datetime
    joined: bool
    key: tuple[bytes, bytes, bytes]


class _Truncated(Exception):
    def __init__(self, layer):
        super().__init__(layer)
        self.layer = layer


def _could_be_prefix(text, segments):
    """Whether ``text`` can still grow into a line matching ``segments``."""
    pos = 0
    for kind, spec in segments:
        chunk = text[pos:]
        if not chunk:
            return True
        if kind == 'lit':
            size = min(len(chunk), len(spec))
            if chunk[:size] != spec[:size]:
                return False
            pos += size
        elif kind == 'dig':
            size = 0
            while size < len(chunk) and chunk[size] in _DIGITS:
                size += 1
            if size == len(chunk):
                return True
            if size < spec:
                return False
            pos += size
        elif kind == 'word':
            if chunk[0] not in _WORD:
                return False
            pos += 1
        else:
            if any(item.startswith(chunk) for item in spec):
                return True
            matched = [item for item in spec if chunk.startswith(item)]
            if not matched:
                return False
            pos += len(matched[0])
    return True


def _prefix_stage(text, segments):
    """Whether ``text`` is still inside the shared log header or already in a
    meeting-event prefix."""
    pos = 0
    for kind, spec in segments:
        if kind == 'alt':
            return 'event_prefix' if pos < len(text) else 'common_header'
        chunk = text[pos:]
        if not chunk:
            return 'common_header'
        if kind == 'lit':
            size = min(len(chunk), len(spec))
            pos += size
            if size < len(spec):
                return 'common_header'
        elif kind == 'dig':
            size = 0
            while size < len(chunk) and chunk[size] in _DIGITS:
                size += 1
            if size == len(chunk):
                return 'common_header'
            pos += size
        elif kind == 'word':
            pos += 1
    return 'event_prefix' if pos < len(text) else 'common_header'


def _result(state, reason, meeting_id=None, detail=None):
    return {'state': state, 'meeting_id': meeting_id, 'reason': reason,
            'detail': detail}


def _ms(seconds):
    return None if seconds is None else int(seconds * 1000)


@dataclass
class _LineTail:
    path: Path
    layer: str
    prefixes: tuple
    offset: int = 0
    leftover: bytes = b''

    def read_complete_lines(self):
        size = self.path.stat().st_size
        if size < self.offset:
            raise _Truncated(self.layer)
        with self.path.open('rb') as stream:
            stream.seek(self.offset)
            data = stream.read()
        end = data.rfind(b'\n')
        if end < 0:
            self.leftover = data
            return []
        complete = data[:end + 1]
        self.leftover = data[end + 1:]
        self.offset += len(complete)
        return complete.splitlines()

    def tail_kind(self):
        """``suspect`` tails can still grow into a meeting event, ``ordinary``
        tails are stamped lines that cannot, ``None`` when no stamped tail."""
        if not PARTIAL_STAMP.match(self.leftover):
            return None
        if _could_be_prefix(self.leftover[12:], self.prefixes):
            return 'suspect'
        return 'ordinary'

    def suspect_stage(self):
        return _prefix_stage(self.leftover[12:], self.prefixes)


class _RtcLayer:
    def __init__(self):
        self.active = {}
        self.closed = set()
        self.counts = Counter()

    def apply(self, event):
        key = event.key
        if event.joined:
            if key in self.active or key in self.closed:
                self.counts['repeated_key'] += 1
                return
            self.active[key] = event
            return
        join = self.active.pop(key, None)
        if join is None:
            self.counts['duplicate_leave' if key in self.closed
                        else 'unmatched_leave'] += 1
            return
        self.closed.add(key)


class _FalconLayer:
    def __init__(self):
        self.state = 'unknown'
        self.success_at = None
        self.last_pair = None
        self.pending = None

    def consume(self, line, at):
        match = FALCON_PREFIX.match(line)
        if not match:
            return
        detail = match.group(2)
        join = FALCON_JOIN.match(detail)
        success = FALCON_SUCCESS.match(detail)
        if join:
            self.pending = (join.group(1), join.group(2))
            self.state, self.success_at = 'unknown', None
        elif success:
            pair = (success.group(1), success.group(2))
            if self.pending == pair:
                self.state, self.success_at, self.last_pair = 'joined', at, pair
            else:
                self.state, self.success_at, self.last_pair = 'unknown', None, None
            self.pending = None
        elif detail.startswith(FALCON_LEAVE_MARKERS):
            self.state, self.success_at, self.pending = 'left', None, None
        elif detail.startswith(FALCON_STATE_CHANGE):
            if b', state: 0,' not in detail:
                self.state, self.success_at, self.pending = 'unknown', None, None
        elif detail.startswith(FALCON_UNRESOLVED_PREFIXES):
            self.state, self.success_at, self.pending = 'unknown', None, None


def _file_date(path):
    for pattern in (_sdk_date, _falcon_date):
        match = pattern.match(path.name)
        if match:
            try:
                return date.fromisoformat(match.group(1))
            except ValueError:
                return None
    return None


def _event_time(day, stamp):
    try:
        parsed = dt_time.fromisoformat(stamp.decode('ascii'))
    except (UnicodeDecodeError, ValueError):
        return None
    return datetime.combine(day, parsed)


def parse_rtc_line(line, day):
    match = RTC_HEADER.match(line)
    if not match:
        return None, None
    stamp, action, room, uid = match.groups()
    if not line.endswith(b'\n'):
        return None, 'incomplete'
    at = _event_time(day, stamp)
    if at is None:
        return None, 'incomplete'
    joined = action == b'OnSignalingJoinRoomAck'
    body = line.rstrip(b'\r\n')
    sid = (RTC_ACK if joined else RTC_LEAVE).match(body, match.end())
    if not uid or not sid:
        return None, 'ignored_ack' if joined else 'unkeyed_leave'
    return _RtcEvent(at, joined, (room, uid, sid.group(1))), None


def _classify_rtc_line(line):
    if not line:
        return 'ordinary'
    body = line[12:]
    if body.startswith(b'[RTCRoom][I][') or b'](rtc_room.cc:' in body:
        if b': LeaveRoom: ' in line:
            return 'leave'
        if b': OnSignalingJoinRoomAck: ' in line:
            return 'other_meeting'
    return 'ordinary'


def _classify_falcon_line(line):
    if not line:
        return 'ordinary'
    body = line[12:]
    match = FALCON_PREFIX.match(line)
    if match:
        detail = match.group(2)
    elif b'[BYTEVIEW-BYTERTC]: ' in body:
        detail = body.split(b'[BYTEVIEW-BYTERTC]: ', 1)[1]
    else:
        return 'ordinary'
    if detail.startswith(FALCON_LEAVE_MARKERS):
        return 'leave'
    if (FALCON_JOIN.match(detail) or FALCON_SUCCESS.match(detail)
            or detail.startswith(FALCON_STATE_CHANGE)
            or detail.startswith(FALCON_UNRESOLVED_PREFIXES)):
        return 'other_meeting'
    return 'ordinary'


class ByteViewLogWatcher:
    """Incrementally reads both ByteView layers for today and the prior day."""

    TAIL_GRACE = 0.05
    TAIL_STEP = 0.01
    TAIL_ATTEMPTS = 64

    def __init__(self, log_root, *, day_provider=date.today,
                 tail_grace=TAIL_GRACE, tail_step=TAIL_STEP,
                 sleep=time.sleep, clock=time.monotonic):
        self.log_root = Path(log_root) if log_root is not None else None
        self.day_provider = day_provider
        self.tail_grace = tail_grace
        self.tail_step = tail_step
        self._sleep = sleep
        self._clock = clock
        self.reset()

    def reset(self):
        self._rtc = _RtcLayer()
        self._falcon = _FalconLayer()
        self._sdk_tails = {}
        self._falcon_tails = {}
        self._suspects = {}
        self._gap = False
        self._detail = None
        self._tails: dict[str, str | None] = {'rtc': None, 'falcon': None}

    def diagnostics(self):
        """Sanitised layer facts for logs: no paths, content or identifiers."""
        return {'rtc_cycles': len(self._rtc.active), 'falcon': self._falcon.state,
                'rtc_tail': self._tails['rtc'], 'falcon_tail': self._tails['falcon']}

    def _discover(self, root):
        today = self.day_provider()
        days = (today, today - timedelta(days=1))
        sdk_dir = root / 'rtc-sdk'
        sdk_files = []
        if sdk_dir.is_dir():
            for day in days:
                sdk_files.extend(sorted(sdk_dir.glob(f'{day}_??????_rtclog.log')))
        falcon_files = [path for day in days
                        if (path := root /
                            f'byteview-PCSDK-FALCON_{day}.log').is_file()]
        return sdk_files, falcon_files

    def _layer_of(self, path):
        return 'rtc' if path in self._sdk_tails else 'falcon'

    def refresh(self):
        root = self.log_root
        if root is None or not root.is_dir():
            return _result('unknown', 'log_missing')
        sdk_files, falcon_files = self._discover(root)
        if not sdk_files and not falcon_files:
            return _result('unknown', 'no_logs')
        tracked = set(self._sdk_tails) | set(self._falcon_tails)
        gone = [path for path in tracked - set(sdk_files) - set(falcon_files)
                if not path.is_file()]
        detail = None
        if gone:
            detail = f'{self._layer_of(gone[0])}_file_gone'
            self.reset()
        try:
            issues = self._read_new_lines(sdk_files, falcon_files)
        except _Truncated as exc:
            self.reset()
            detail = f'{exc.layer}_truncated'
            try:
                issues = self._read_new_lines(sdk_files, falcon_files)
            except _Truncated as again:
                issues = [f'{again.layer}_truncated']
        self._gap = detail is not None or bool(issues)
        self._detail = detail or (issues[0] if issues else None)
        return self._combine()

    def _apply_lines(self, layer, lines, day, issues, rtc_events):
        if layer == 'rtc':
            for line in lines:
                event, issue = parse_rtc_line(line + b'\n', day) if day else (None, 'bad_name')
                if issue and issue != 'unkeyed_leave':
                    issues.append(f'rtc_{issue}')
                if event is not None:
                    rtc_events.append(event)
            return
        if day is None:
            return
        for line in lines:
            at = _event_time(day, line[:12])
            if at is not None:
                self._falcon.consume(line, at)

    def _flush_rtc(self, rtc_events):
        for event in sorted(rtc_events, key=lambda item: item.at):
            self._rtc.apply(event)
        rtc_events.clear()

    def _begin_suspect(self, path, layer, tail):
        if path in self._suspects:
            self._suspects[path]['first_line'] = None
            self._suspects[path]['failed'] = False
            return
        seq = next_event_seq()
        self._suspects[path] = {'seq': seq, 'started': self._clock(),
                                'layer': layer, 'first_line': None,
                                'unresolved_logged': False}
        LOG.info('local presence tail_suspect seq=%d layer=%s stage=%s',
                 seq, layer, tail.suspect_stage())

    def _finish_suspect(self, path, layer, tail):
        info = self._suspects[path]
        kind = tail.tail_kind()
        if kind == 'suspect' or info.get('failed'):
            if not info['unresolved_logged']:
                info['unresolved_logged'] = True
                elapsed = max(0.0, self._clock() - info['started'])
                LOG.info('local presence tail_resolved seq=%d tail_seq=%d layer=%s '
                         'outcome=unresolved fill_ms=%d review_reset=%s',
                         next_event_seq(), info['seq'], layer,
                         _ms(elapsed) or 0, True)
            return f'{layer}_suspect_tail'
        self._suspects.pop(path)
        if info['first_line'] is not None:
            line = info['first_line']
        else:
            line = tail.leftover
        outcome = (_classify_rtc_line(line) if layer == 'rtc'
                   else _classify_falcon_line(line))
        elapsed = max(0.0, self._clock() - info['started'])
        LOG.info('local presence tail_resolved seq=%d tail_seq=%d layer=%s '
                 'outcome=%s fill_ms=%d review_reset=%s', next_event_seq(),
                 info['seq'], layer, outcome, _ms(elapsed) or 0,
                 outcome != 'ordinary')
        return None

    def _read_new_lines(self, sdk_files, falcon_files):
        """Consume new complete lines; return this round's gap codes."""
        issues = []
        rtc_events = []
        tails = []
        for path in sdk_files:
            tail = self._sdk_tails.setdefault(
                path, _LineTail(path, 'rtc', RTC_EVENT_PREFIX))
            tails.append(('rtc', path, tail, _file_date(path)))
        for path in sorted(falcon_files, key=lambda item: _file_date(item) or date.min):
            tail = self._falcon_tails.setdefault(
                path, _LineTail(path, 'falcon', FALCON_EVENT_PREFIX))
            tails.append(('falcon', path, tail, _file_date(path)))
        for layer, path, tail, day in tails:
            lines = tail.read_complete_lines()
            if lines and path in self._suspects:
                info = self._suspects[path]
                if info['first_line'] is None:
                    info['first_line'] = lines[0]
            self._apply_lines(layer, lines, day, issues, rtc_events)
        self._flush_rtc(rtc_events)

        for layer, path, tail, day in tails:
            if tail.tail_kind() == 'suspect':
                self._begin_suspect(path, layer, tail)

        attempts = 0
        while True:
            pending = [item for item in tails if item[2].tail_kind() == 'suspect'
                       and not self._suspects[item[1]].get('failed')]
            if not pending or attempts >= self.TAIL_ATTEMPTS:
                break
            deadline = min(self._suspects[path]['started']
                           for _layer, path, _tail, _day in pending) + self.tail_grace
            remaining = deadline - self._clock()
            if remaining <= 0:
                break
            self._sleep(min(self.tail_step, remaining))
            attempts += 1
            for layer, path, tail, day in pending:
                try:
                    lines = tail.read_complete_lines()
                except OSError:
                    self._suspects[path]['failed'] = True
                    continue
                if lines and path in self._suspects:
                    info = self._suspects[path]
                    if info['first_line'] is None:
                        info['first_line'] = lines[0]
                self._apply_lines(layer, lines, day, issues, rtc_events)
            self._flush_rtc(rtc_events)

        unresolved = set()
        for layer, path, tail, day in tails:
            if path in self._suspects:
                issue = self._finish_suspect(path, layer, tail)
                if issue:
                    unresolved.add(issue)
        for layer in ('rtc', 'falcon'):
            seen = [tail.tail_kind() for kind, _path, tail, _day in tails
                    if kind == layer]
            if f'{layer}_suspect_tail' in unresolved:
                self._tails[layer] = 'suspect'
            elif 'suspect' in seen:
                self._tails[layer] = 'suspect'
                unresolved.add(f'{layer}_suspect_tail')
            elif 'ordinary' in seen:
                self._tails[layer] = 'ordinary'
            else:
                self._tails[layer] = None
        issues.extend(sorted(unresolved))
        return issues

    def _combine(self):
        if self._gap:
            return _result('unknown', 'log_gap', detail=self._detail)
        active = list(self._rtc.active.values())
        if not active and self._falcon.state == 'left':
            return _result('left', 'left')
        if len(active) != 1:
            return _result('unknown', 'conflicting_cycles' if len(active) > 1
                           else 'no_active_cycle')
        join = active[0]
        if self._falcon.state != 'joined' or self._falcon.success_at is None:
            return _result('unknown', 'layer_mismatch')
        room_raw, uid_raw, _session = join.key
        pair = (room_raw.decode('ascii', 'replace'),
                uid_raw.decode('ascii', 'replace'))
        if self._falcon.last_pair != (room_raw, uid_raw):
            return _result('unknown', 'layer_mismatch')
        delta = abs((join.at - self._falcon.success_at).total_seconds())
        if delta > 1.0:
            return _result('unknown', 'layer_timing')
        meeting_id = pair[0]
        if not re.fullmatch(r'[0-9]{1,64}', meeting_id):
            return _result('unknown', 'bad_meeting_id')
        return _result('joined', 'joined', meeting_id)


class LocalMeetingPresence:
    """Threaded watcher that applies the startup review window before joining."""

    def __init__(self, *, log_root=None, review_seconds=REVIEW_SECONDS,
                 poll_interval=POLL_INTERVAL, clock=time.monotonic,
                 day_provider=date.today, on_change=None, watcher_factory=None):
        self.log_root = log_root
        self.review_seconds = review_seconds
        self.poll_interval = poll_interval
        self.clock = clock
        self.day_provider = day_provider
        self.on_change = on_change
        self._watcher_factory = watcher_factory
        self._watcher = None
        self._thread = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._poll_lock = threading.Lock()
        self._state = _result('unknown', 'not_started')
        self._pending_join = None
        self._changed_at = None
        self._last_tails = (None, None)
        self._last_failure = None

    def snapshot(self):
        with self._lock:
            return dict(self._state)

    def set_on_change(self, callback):
        self.on_change = callback

    def _ensure_watcher(self):
        if self._watcher is not None:
            return self._watcher
        if self._watcher_factory is not None:
            self._watcher = self._watcher_factory()
        else:
            root = self.log_root
            if root is None:
                from . import platforms
                root = platforms.presence_log_root()
            self._watcher = ByteViewLogWatcher(
                root, day_provider=self.day_provider)
        return self._watcher

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._ensure_watcher()
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name='local-meeting-presence')
        self._thread.start()

    def stop(self):
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.0)
        self._thread = None

    def _run(self):
        while not self._stop.is_set():
            try:
                self.poll_once()
                self._last_failure = None
            except Exception as exc:  # noqa: BLE001 - the poll thread must survive
                failure = (type(exc).__name__, getattr(exc, 'errno', None))
                if failure != self._last_failure:
                    self._last_failure = failure
                    self._log_poll_failure(exc)
                self._publish(_result('unknown', 'error', detail='read_error'))
            self._stop.wait(self.poll_interval)

    def poll_once(self):
        with self._poll_lock:
            watcher = self._ensure_watcher()
            started = self.clock()
            raw = watcher.refresh()
            now = self.clock()
            poll_ms = _ms(now - started)
            facts = self._facts(watcher)
            self._log_tails(facts, poll_ms)
            if raw['state'] == 'joined':
                key = ('joined', raw['meeting_id'])
                if self._pending_join is None or self._pending_join[0] != key:
                    self._pending_join = (key, now)
                    if self._published_key() != key:
                        self._log(logging.INFO, 'review_started', facts,
                                  candidate='joined', review_s=self.review_seconds,
                                  poll_ms=poll_ms)
                    return self.snapshot()
                if now - self._pending_join[1] < self.review_seconds:
                    return self.snapshot()
                self._pending_join = None
                self._publish(raw, now, facts, poll_ms)
                return self.snapshot()
            if (self._pending_join is not None
                    and self._published_key() != self._pending_join[0]):
                self._log(logging.INFO, 'review_cancelled', facts,
                          candidate='joined',
                          review_age_ms=_ms(now - self._pending_join[1]),
                          poll_ms=poll_ms)
            self._pending_join = None
            self._publish(raw, now, facts, poll_ms)
            return self.snapshot()

    def _published_key(self):
        current = self.snapshot()
        return ('joined', current['meeting_id']) if current['state'] == 'joined' else None

    @staticmethod
    def _facts(watcher):
        diagnostics = getattr(watcher, 'diagnostics', None)
        return diagnostics() if callable(diagnostics) else {}

    def _log(self, level, event, facts, **fields):
        record = dict(facts)
        record.update(fields)
        LOG.log(level, 'local presence %s seq=%d %s', event, next_event_seq(),
                ' '.join(f'{key}={value}' for key, value in record.items()))

    def _log_tails(self, facts, poll_ms):
        tails = (facts.get('rtc_tail'), facts.get('falcon_tail'))
        if tails == self._last_tails:
            return
        self._last_tails = tails
        self._log(logging.DEBUG, 'tails', facts, poll_ms=poll_ms)

    @staticmethod
    def _log_poll_failure(exc):
        if isinstance(exc, OSError):
            LOG.error('local presence poll failed seq=%d error=%s errno=%s',
                      next_event_seq(), type(exc).__name__, exc.errno)
            return
        LOG.exception('local presence poll failed seq=%d', next_event_seq())

    def _publish(self, raw, now=None, facts=None, poll_ms=None):
        state = _result(raw.get('state', 'unknown'),
                        raw.get('reason') or raw.get('state', 'unknown'),
                        raw.get('meeting_id') if raw.get('state') == 'joined' else None,
                        raw.get('detail'))
        with self._lock:
            previous = dict(self._state)
            changed = state != self._state
            if changed:
                self._state = state
        if changed:
            moment = self.clock() if now is None else now
            since = None if self._changed_at is None else _ms(moment - self._changed_at)
            self._changed_at = moment
            self._log(logging.INFO, 'changed', facts or {},
                      state=f'{state["state"]}/{state["reason"]}',
                      prev=f'{previous["state"]}/{previous["reason"]}',
                      detail=state['detail'], since_ms=since, poll_ms=poll_ms)
        if changed and self.on_change is not None:
            try:
                self.on_change(dict(state))
            except Exception:
                LOG.exception('local meeting presence callback failed')
        return state
