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

_sdk_date = re.compile(r"^(\d{4}-\d\d-\d\d)_\d{6}_rtclog\.log$")
_falcon_date = re.compile(r"^byteview-PCSDK-FALCON_(\d{4}-\d\d-\d\d)\.log$")


@dataclass(frozen=True)
class _RtcEvent:
    at: datetime
    joined: bool
    key: tuple[bytes, bytes, bytes]


class _Truncated(Exception):
    pass


@dataclass
class _LineTail:
    path: Path
    offset: int = 0
    leftover: bytes = b''

    def read_complete_lines(self):
        size = self.path.stat().st_size
        if size < self.offset:
            raise _Truncated()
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

    def incomplete_event(self):
        return bool(PARTIAL_STAMP.match(self.leftover))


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


class ByteViewLogWatcher:
    """Incrementally reads both ByteView layers for today and the prior day."""

    def __init__(self, log_root, *, day_provider=date.today):
        self.log_root = Path(log_root) if log_root is not None else None
        self.day_provider = day_provider
        self.reset()

    def reset(self):
        self._rtc = _RtcLayer()
        self._falcon = _FalconLayer()
        self._sdk_tails = {}
        self._falcon_tails = {}
        self._gap = False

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

    def refresh(self):
        root = self.log_root
        if root is None or not root.is_dir():
            return {'state': 'unknown', 'meeting_id': None, 'reason': 'log_missing'}
        sdk_files, falcon_files = self._discover(root)
        if not sdk_files and not falcon_files:
            return {'state': 'unknown', 'meeting_id': None, 'reason': 'no_logs'}
        discovered = set(sdk_files) | set(falcon_files)
        tracked = set(self._sdk_tails) | set(self._falcon_tails)
        transient_gap = any(not path.is_file() for path in tracked - discovered)
        if transient_gap:
            self.reset()
        try:
            issues = self._read_new_lines(sdk_files, falcon_files)
        except _Truncated:
            self.reset()
            transient_gap = True
            try:
                issues = self._read_new_lines(sdk_files, falcon_files)
            except _Truncated:
                return {'state': 'unknown', 'meeting_id': None,
                        'reason': 'log_gap'}
        self._gap = transient_gap or issues
        return self._combine()

    def _read_new_lines(self, sdk_files, falcon_files):
        sdk_events = []
        issues = 0
        for path in sdk_files:
            tail = self._sdk_tails.setdefault(path, _LineTail(path))
            day = _file_date(path)
            for line in tail.read_complete_lines():
                event, issue = parse_rtc_line(line + b'\n', day) if day else (None, 'bad_name')
                if issue and issue != 'unkeyed_leave':
                    issues += 1
                if event is not None:
                    sdk_events.append(event)
            if tail.incomplete_event():
                issues += 1
        for event in sorted(sdk_events, key=lambda item: item.at):
            self._rtc.apply(event)

        for path in sorted(falcon_files, key=lambda item: _file_date(item) or date.min):
            tail = self._falcon_tails.setdefault(path, _LineTail(path))
            day = _file_date(path)
            for line in tail.read_complete_lines():
                if day is not None:
                    at = _event_time(day, line[:12])
                    if at is not None:
                        self._falcon.consume(line, at)
            if tail.incomplete_event():
                issues += 1
        return issues > 0

    def _combine(self):
        if self._gap or self._rtc.counts.get('ignored_ack'):
            return {'state': 'unknown', 'meeting_id': None, 'reason': 'log_gap'}
        active = list(self._rtc.active.values())
        if not active and self._falcon.state == 'left':
            return {'state': 'left', 'meeting_id': None, 'reason': 'left'}
        if len(active) != 1:
            reason = 'conflicting_cycles' if len(active) > 1 else 'no_active_cycle'
            return {'state': 'unknown', 'meeting_id': None, 'reason': reason}
        join = active[0]
        if self._falcon.state != 'joined' or self._falcon.success_at is None:
            return {'state': 'unknown', 'meeting_id': None,
                    'reason': 'layer_mismatch'}
        room_raw, uid_raw, _session = join.key
        pair = (room_raw.decode('ascii', 'replace'),
                uid_raw.decode('ascii', 'replace'))
        if self._falcon.last_pair != (room_raw, uid_raw):
            return {'state': 'unknown', 'meeting_id': None,
                    'reason': 'layer_mismatch'}
        delta = abs((join.at - self._falcon.success_at).total_seconds())
        if delta > 1.0:
            return {'state': 'unknown', 'meeting_id': None,
                    'reason': 'layer_timing'}
        meeting_id = pair[0]
        if not re.fullmatch(r'[0-9]{1,64}', meeting_id):
            return {'state': 'unknown', 'meeting_id': None,
                    'reason': 'bad_meeting_id'}
        return {'state': 'joined', 'meeting_id': meeting_id, 'reason': 'joined'}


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
        self._state = {'state': 'unknown', 'meeting_id': None,
                       'reason': 'not_started'}
        self._pending_join = None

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
            except Exception:
                LOG.exception('local meeting presence poll failed')
                self._publish({'state': 'unknown', 'meeting_id': None,
                               'reason': 'error'})
            self._stop.wait(self.poll_interval)

    def poll_once(self):
        with self._poll_lock:
            raw = self._ensure_watcher().refresh()
            now = self.clock()
            if raw['state'] == 'joined':
                key = ('joined', raw['meeting_id'])
                if self._pending_join is None or self._pending_join[0] != key:
                    self._pending_join = (key, now)
                    return self.snapshot()
                if now - self._pending_join[1] < self.review_seconds:
                    return self.snapshot()
                self._pending_join = None
                self._publish(raw)
                return self.snapshot()
            self._pending_join = None
            self._publish(raw)
            return self.snapshot()

    def _publish(self, raw):
        state = {
            'state': raw.get('state', 'unknown'),
            'meeting_id': raw.get('meeting_id') if raw.get('state') == 'joined' else None,
            'reason': raw.get('reason') or raw.get('state', 'unknown'),
        }
        with self._lock:
            changed = state != self._state
            if changed:
                self._state = state
        if changed and self.on_change is not None:
            try:
                self.on_change(dict(state))
            except Exception:
                LOG.exception('local meeting presence callback failed')
        return state
