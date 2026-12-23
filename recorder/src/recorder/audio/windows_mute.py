"""Read the local user's Feishu meeting mute state via Windows UI Automation.

Unknown and stale readings are deliberately not interpreted as unmuted.
This module only detects state; the capture source must enforce the gate.
"""
import ctypes
from ctypes import wintypes
import logging
import os
import threading
import time

MEETING_HINTS = ('飞书会议', 'Feishu Meeting', 'Lark Meeting')
BROWSER_HINTS = ('google chrome', 'microsoft edge', 'firefox', '豆包', 'doubao')
LOG = logging.getLogger(__name__)


def button_state(name):
    """Return current mute state; button text describes the opposite action."""
    return {'打开麦克风': True, '关闭麦克风': False}.get((name or '').strip())


def _process_name(pid):
    if not pid:
        return ''
    try:
        kernel = ctypes.windll.kernel32
        kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD,
                                                      wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
        kernel.QueryFullProcessImageNameW.restype = wintypes.BOOL
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        kernel.CloseHandle.restype = wintypes.BOOL
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return ''
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(len(buf))
            if kernel.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                return buf.value.rsplit('\\', 1)[-1].lower()
        finally:
            kernel.CloseHandle(handle)
    except Exception:
        pass
    return ''


def _self_name():
    name = os.environ.get('FEISHU_SELF_NAME', '').strip()
    if name:
        return name
    try:
        buf = ctypes.create_unicode_buffer(257)
        size = ctypes.c_ulong(len(buf))
        if ctypes.windll.secur32.GetUserNameExW(3, buf, ctypes.byref(size)):
            return buf.value.strip()
    except Exception:
        pass
    return ''


def _walk(control, depth=0, *, errors=None, parents=()):
    if depth > 12:
        return
    try:
        children = control.GetChildren()
    except Exception as exc:
        if errors is not None and not errors:
            errors.append(str(exc))
        return
    for child in children:
        chain = parents + (control,)
        yield child, chain
        yield from _walk(child, depth + 1, errors=errors, parents=chain)


def _normal(name):
    return ''.join((name or '').split()).lower()


def _clip(value, limit=80):
    text = str(value or '').replace('\n', ' ').replace('\r', ' ')
    return text if len(text) <= limit else text[:limit - 1] + '…'


def _describe(control):
    try:
        class_name = control.ClassName or ''
    except Exception:
        class_name = ''
    try:
        name = control.Name or ''
    except Exception:
        name = ''
    if class_name:
        return f'{_clip(class_name, 50)}({_clip(name, 50)})'
    return _clip(name, 60) or type(control).__name__


def _matches_target(name, target):
    normalized = _normal(name)
    if not normalized or not target:
        return False
    return target in normalized or normalized in target


def _self_names(parents, target):
    names = []
    for parent in parents[1:]:
        try:
            name = parent.Name or ''
        except Exception:
            continue
        if _matches_target(name, target):
            names.append(name)
    return names


def detect_raw(auto, self_name):
    """Return (muted or None, source, detail, meeting window found)."""
    windows = []
    for win in auto.GetRootControl().GetChildren():
        try:
            name = win.Name or ''
            rect = win.BoundingRectangle
            if not any(hint in name for hint in MEETING_HINTS):
                continue
            if any(hint in name.lower() for hint in BROWSER_HINTS):
                continue
            if rect.width() <= 0 or rect.height() <= 0:
                continue
            proc = _process_name(int(win.ProcessId))
            if proc and 'feishu' not in proc and 'lark' not in proc:
                continue
            windows.append(win)
        except Exception:
            continue
    if not windows:
        return None, 'none', '未找到飞书会议窗口', False

    # Check the preferred control during traversal rather than waiting for
    # the entire tree. Retain descendants only for the scoped fallback.
    trees = []
    errors = []
    for win in windows:
        pairs = []
        trees.append((win, pairs))
        for child, parents in _walk(win, errors=errors):
            pairs.append((child, parents))
            try:
                if child.ClassName == 'MiniDialogMicrophoneButton':
                    state = button_state(child.Name)
                    if state is not None:
                        return state, 'floating_toolbar', f'icon={_describe(child)}', True
            except Exception:
                continue
    target = _normal(self_name)
    row_samples = []
    icon_candidates = []
    matched_self_row = False
    for win, pairs in trees:
        for row, _ in pairs:
            try:
                if row.ControlTypeName != 'ListItemControl':
                    continue
                name = row.Name or ''
                if not name:
                    continue
                if len(row_samples) < 8 and name not in row_samples:
                    row_samples.append(_clip(name, 60))
                if not _matches_target(name, target):
                    continue
                matched_self_row = True
                rect = row.BoundingRectangle
                if rect.width() <= 0 or rect.height() <= 0:
                    continue
                buttons = []
                for child, _ in _walk(row, errors=errors):
                    state = button_state(child.Name)
                    if state is not None:
                        buttons.append((state, child))
                if not buttons:
                    continue
                state = True if any(item[0] is True for item in buttons) else False
                icon = next(child for value, child in buttons if value is state)
                detail = f'row={_clip(name, 60)}; icon={_describe(icon)}'
                return state, 'participant_row', detail, True
            except Exception as exc:
                if len(errors) < 2:
                    errors.append(f'row: {exc}')
                continue
    # Participant view icons are per-participant. Only accept one whose ancestor
    # chain identifies the local user; a global scan can read someone else's mic.
    for win, pairs in trees:
        for child, parents in pairs:
            try:
                if child.ClassName not in ('ParticipantViewMicrophoneButton', 'ParticipantMicrophoneIcon'):
                    continue
                description = _describe(child)
                if len(icon_candidates) < 8 and description not in icon_candidates:
                    icon_candidates.append(description)
                state = button_state(child.Name)
                if state is None:
                    continue
                owners = _self_names(parents, target)
                if not owners:
                    continue
                detail = f'owner={_clip(owners[-1], 60)}; icon={description}'
                return state, 'participant_view', detail, True
            except Exception as exc:
                if len(errors) < 2:
                    errors.append(f'view: {exc}')
                continue
    diagnostic = [f'self={_clip(self_name, 60)!r}', f'windows={len(windows)}']
    if target:
        diagnostic.append(f'self_row={matched_self_row}')
    if row_samples:
        diagnostic.append('rows=' + '|'.join(row_samples))
    if icon_candidates:
        diagnostic.append('icons=' + '|'.join(icon_candidates))
    if errors:
        diagnostic.append('uia_error=' + _clip(errors[0], 120))
    detail = '未找到本机的麦克风状态控件（' + '; '.join(diagnostic) + '）'
    return None, 'unknown', detail, True


class FeishuMuteDetector:
    """Poll UIA and publish a fail-closed, debounced snapshot."""

    def __init__(self, *, interval=0.3, stale_after=2.0, clock=time.monotonic):
        self.interval = interval
        self.stale_after = stale_after
        self.clock = clock
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._state = {'muted': None, 'known': False, 'source': 'none',
                       'detail': '未启动', 'in_meeting': False, 'updated_at': 0.0}
        self._pending = None
        self._count = 0

    def apply(self, muted, source, detail, in_meeting, *, scan_ms=None):
        now = self.clock()
        with self._lock:
            if muted is None:
                self._pending, self._count = None, 0
                self._state = dict(muted=None, known=False, source=source,
                                   detail=detail, in_meeting=in_meeting, updated_at=now,
                                   scan_ms=scan_ms)
                return
            # Confirm on the mute value alone: the UI source may move between
            # the floating toolbar and the participant view while the value is
            # unchanged, and that must not close the gate for a poll.
            if muted == self._pending:
                self._count += 1
            else:
                self._pending, self._count = muted, 1
            # A new raw signal immediately closes the gate until confirmed.
            if self._count < 2:
                pending_detail = f'等待状态确认：{detail}' if detail else '等待状态确认'
                self._state = dict(muted=None, known=False, source=source,
                                   detail=pending_detail, in_meeting=in_meeting, updated_at=now,
                                   scan_ms=scan_ms)
            else:
                self._state = dict(muted=muted, known=True, source=source,
                                   detail=detail, in_meeting=in_meeting, updated_at=now,
                                   scan_ms=scan_ms)

    def get_state(self):
        with self._lock:
            state = dict(self._state)
        state['age_ms'] = (self.clock() - state['updated_at']) * 1000
        if state['age_ms'] > self.stale_after * 1000:
            state.update(muted=None, known=False, source='stale', detail='检测状态已过期')
        return state

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name='feishu-mute', daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        self.apply(None, 'stopped', '检测已停止', False)

    def _loop(self):
        try:
            import uiautomation as auto
            with auto.UIAutomationInitializerInThread():
                self_name = _self_name()
                LOG.info('mute detector started self_name=%r', self_name)
                while not self._stop.is_set():
                    started = self.clock()
                    try:
                        result = detect_raw(auto, self_name)
                    except Exception as exc:
                        LOG.warning('mute detector scan failed self_name=%r: %s', self_name, exc)
                        result = (None, 'error', str(exc), False)
                    self.apply(*result, scan_ms=(self.clock() - started) * 1000)
                    self._stop.wait(self.interval)
        except Exception as exc:
            self.apply(None, 'error', str(exc), False)
