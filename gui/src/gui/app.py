"""Qt application glue: controller (state machine) + main window.

Synchronous core methods (do_*) are headless-testable; their async wrappers
(run in a worker thread, marshal back via queued signals) plus QTimer wiring
make the UI responsive. HTTP calls block only inside the worker thread.
"""
import logging
import sys
import threading
import time
from pathlib import Path
from typing import Any, cast

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QApplication, QFileDialog, QMainWindow,
                               QMessageBox, QStackedWidget, QWidget)

from . import __version__
from . import autostart
from . import config as config_mod
from . import diagnostics as diagnostics_mod
from . import notifications as notifications_mod
from . import platforms
from .api import ApiError, GuiApiClient, NetworkError
from .event_seq import next_event_seq
from .login import LoginFlow
from .presence import PresenceReporter
from .permissions import all_granted, default_permissions, screen_permission_error
from .sessions import normalize_sessions
from .auto_online import AutoReconnect
from .local_meeting import LocalMeetingPresence
from .ui.pages import (BindingConflictDialog, DashboardPage, LoginPage,
                       SettingsDialog)
from .ui.permissions import PermissionsDialog
from .ui.popup import PopupManager
from .ui.tray import IDLE_COLOR, TrayIcon, brand_icon
from .ui.update import DownloadDialog, ForcedDialog, RecommendedDialog
from .update import KIND_FORCED, KIND_RECOMMENDED, Updater

LOG = logging.getLogger(__name__)

LOGIN_POLL_INTERVAL_MS = 2500
SESSION_POLL_INTERVAL_MS = 10_000
SESSION_POLL_CAPTURING_MS = 5_000
CAPTURE_STATS_INTERVAL_MS = 1_000
PRESENCE_TICK_INTERVAL_MS = 1_000
UPDATE_CHECK_INTERVAL_MS = 4 * 60 * 60 * 1000
UPDATE_CHECK_DELAY_MS = 3_000
RELEASES_URL = 'http://meetingadvisor.nioint.com/#download'
WINDOW_WIDTH, WINDOW_HEIGHT = 432, 370
SKIP_TASKLESS_TYPES = (Qt.WindowType.Popup, Qt.WindowType.Tool,
                       Qt.WindowType.ToolTip, Qt.WindowType.SplashScreen)


def _qt_app():
    """QApplication.instance() typed for pyright (QGuiApplication API)."""
    return cast(QApplication | None, QApplication.instance())


class Controller(QObject):
    """Login, settings, and one session's connection lifecycle."""

    page_changed = Signal(str)          # settings|login|listing|capturing|update_required
    login_started = Signal(dict)        # {login_url, device_code, expires_at}
    login_status = Signal(str)          # human text for the login page
    binding_conflict = Signal(dict)     # bound_device when login hits an existing device
    binding_conflict_failed = Signal(str)
    binding_conflict_closed = Signal()
    stopped_session_changed = Signal(str)
    sessions_updated = Signal(dict)     # normalized snapshot
    offline_changed = Signal(bool)
    update_required = Signal(dict)      # announced once per process {min_supported, ...}
    capture_started = Signal(dict)      # selected session item
    capture_stats = Signal(dict)        # CaptureJob.stats()
    capture_finished = Signal(dict)     # CaptureJob.result
    permissions_required = Signal(dict)
    auto_online_started = Signal(dict)
    diagnostics_changed = Signal(bool, bool)  # enabled, has exportable session
    notification_popup = Signal(dict)
    notification_pause_changed = Signal(bool)
    local_presence_changed = Signal(dict)
    presence_confirmed = Signal(dict)
    local_presence_notice = Signal(str)

    def __init__(self, store, *, client_factory=None, job_factory=None,
                 capture_out_root=None, permissions=None, local_presence=None,
                 diagnostics=None, diagnostics_root=None, log_dir=None,
                 notifications_root=None, presence_reporter=None, parent=None):
        super().__init__(parent)
        self.store = store
        self.client_factory = client_factory or (lambda: GuiApiClient(self.server_url))
        self.job_factory = job_factory
        self.capture_out_root = capture_out_root
        self.permissions = permissions
        self._legacy_presence = callable(local_presence)
        self.local_presence: Any = (local_presence if local_presence is not None
                                    else LocalMeetingPresence())
        self.local_state = {'state': 'unknown', 'meeting_id': None,
                            'reason': 'not_started'}
        self._presence_started = False
        self.presence_reporter = (presence_reporter if presence_reporter is not None
                                  else PresenceReporter())
        self._presence_bound_token = None
        self._presence_bound_client = None
        self._last_presence_notice = ''
        self.capture_session = None
        if diagnostics is None:
            if log_dir is None:
                from .logging_setup import log_directory
                log_dir = log_directory()
            diagnostics = diagnostics_mod.DiagnosticsManager(
                store,
                root=diagnostics_root or diagnostics_mod.default_root(),
                capture_root=capture_out_root or platforms.capture_root(),
                log_dir=log_dir)
        self.diagnostics = diagnostics
        state_path = (Path(notifications_root) / notifications_mod.STATE_FILENAME
                      if notifications_root is not None else None)
        self.notification_store = notifications_mod.NotificationStore(state_path)
        self._notifications_supported = True
        self.auto_reconnect = AutoReconnect()
        self.stopped_session_id = store.get(config_mod.KEY_STOPPED_SESSION) or ''
        self._auto_notified_session_id = None
        self._screen_permission_rejected = False
        self._permissions_stop_pending = False
        self._last_permission_check = 0.0
        self.state = 'settings'
        self.client = None
        self.flow = None
        self.token = None
        self.offline = False
        self.job = None
        self.quitting = False
        self.update_info = None
        self._auto_attempted_session_id = None
        self._settings_return_state = 'listing'
        self._binding_conflict_shown = False
        self._gate_stop_job = None
        self._worker_lock = threading.Lock()

    @property
    def capturing(self):
        return self.job is not None and not self.job.finished

    # -- synchronous core (tests call these directly) -------------------------

    @property
    def server_url(self):
        return config_mod.server_url(self.store)

    def do_boot(self):
        self._start_local_presence()
        if config_mod.diagnostics_enabled(self.store):
            self.diagnostics.recover_interrupted()
            self.diagnostics.resume_if_enabled()
        self._emit_diagnostics_changed()
        self.check_permissions()
        state = config_mod.load_state(self.store)
        LOG.info('boot: has_token=%s auto_connect=%s',
                 state['device_token'] is not None, state['auto_connect'])
        self._connect()
        if state['device_token'] is None:
            self._start_login()
        else:
            self.token = state['device_token']
            self._configure_presence_transport()
            self._enter('listing')

    def check_permissions(self):
        if self.permissions is None:
            return True
        snapshot = self.permissions.snapshot()
        if self._screen_permission_rejected:
            snapshot = dict(snapshot, screen='denied', screen_rejected=True)
        if all_granted(snapshot):
            return True
        LOG.warning('macOS permissions required: %s', snapshot)
        self.permissions_required.emit(snapshot)
        return False

    def do_permissions_ready(self):
        if self.quitting or not self.check_permissions():
            return
        # A missing permission consumed the normal one-attempt-per-session guard.
        # Resume only according to the existing automatic connection preference.
        self._auto_attempted_session_id = None
        self.do_poll_sessions()

    def do_edit_server(self):
        """Open settings; an active connection keeps running in the background."""
        if self.state != 'settings':
            self._settings_return_state = self.state
        self._enter('settings')

    def do_close_settings(self):
        """Restore the page that was active before settings opened."""
        if self.state != 'settings':
            return
        self._enter(self._settings_return_state or 'listing')

    def do_save_server(self, url):
        """保存服务器地址：换址清除设备凭据并重新登录；同址直接回列表。"""
        previous = self.server_url
        value = config_mod.normalize_server_url(url)
        if self.capturing:
            if value != previous:
                raise ValueError('请先断开连接，再更改服务器')
            self._enter('capturing')
            return value
        value = config_mod.save_server_url(self.store, url)
        self._connect()
        if value == previous and self.token is not None:
            self._enter('listing')
            return value
        config_mod.clear_device_token(self.store)
        self._clear_notifications_state()
        self.token = None
        self._start_login()
        return value

    def do_start_login(self):
        self._connect()
        self._start_login()

    def _start_login(self):
        assert self.client is not None
        self.stop_presence()
        self.flow = LoginFlow(self.client)
        self._binding_conflict_shown = False
        try:
            start = self.flow.begin()
        except ApiError as exc:
            if exc.code == 'upgrade_required':
                self.enter_update_required({'min_supported': exc.min_supported})
                return None
            LOG.warning('login start failed: %s', exc)
            self._enter('login')
            self.login_status.emit('暂时连不上服务器，请检查网络后点「刷新登录链接」重试')
            return None
        except NetworkError as exc:
            # 服务器不可达等启动期失败：进登录页给状态与「刷新登录链接」重试，
            # 不让 do_boot 在事件循环启动前崩溃。
            LOG.warning('login start failed: %s', exc)
            self._enter('login')
            self.login_status.emit('暂时连不上服务器，请检查网络后点「刷新登录链接」重试')
            return None
        self._enter('login')
        self.login_started.emit(start)
        return start

    def do_login_tick(self):
        if self.flow is None or not self.flow.in_progress:
            return None
        event = self.flow.tick()
        if event['state'] == 'upgrade_required':
            self.enter_update_required({'min_supported': event.get('min_supported')})
        elif event['state'] == 'awaiting_scan':
            self.login_status.emit('等待授权…')
        elif event['state'] == 'unavailable':
            self.login_status.emit('暂时连不上服务器，重试中…')
        elif event['state'] == 'expired':
            self._start_login()  # refresh the login link automatically
            self.login_status.emit('登录链接已过期，已自动换新，请重新打开链接')
        elif event['state'] == 'binding_conflict':
            if not self._binding_conflict_shown:
                self._binding_conflict_shown = True
                bound = event.get('bound_device')
                if not isinstance(bound, dict):
                    bound = {}
                name = bound.get('name') or '另一台电脑'
                self.login_status.emit(f'该账号已绑定「{name}」，请确认是否移除旧电脑并绑定本机')
                self.binding_conflict.emit(dict(bound))
        elif event['state'] == 'completed':
            self._login_completed(event)
        return event

    def _login_completed(self, event):
        LOG.info('login completed')
        self._start_local_presence()
        config_mod.save_device_token(self.store, event['device_token'])
        self.token = event['device_token']
        self.flow = None
        self._binding_conflict_shown = False
        self._notifications_supported = True
        self._configure_presence_transport()
        self._enter('listing')

    def do_replace_device(self):
        if self.flow is None or not self.flow.awaiting_action:
            return None
        event = self.flow.replace()
        if event['state'] == 'completed':
            self.binding_conflict_closed.emit()
            self._login_completed(event)
        elif event['state'] == 'upgrade_required':
            self.binding_conflict_closed.emit()
            self.enter_update_required({'min_supported': event.get('min_supported')})
        elif event['state'] == 'expired':
            self.binding_conflict_closed.emit()
            self._start_login()
            self.login_status.emit('登录链接已过期，已自动换新，请重新打开链接')
        elif event['state'] == 'replace_failed':
            self.binding_conflict_failed.emit('移除旧电脑失败，请重试')
        return event

    def do_cancel_binding_conflict(self):
        if self.flow is not None and self.flow.awaiting_action:
            self.flow.cancel()
        self._binding_conflict_shown = False
        self.binding_conflict_closed.emit()
        self.login_status.emit('已取消换机，请重新获取登录链接后重试')

    def do_poll_sessions(self, *, connect_id=None):
        if self.token is None:
            return None
        if self.client is None:
            self._connect()
        client = self.client
        assert client is not None
        self._configure_presence_transport()
        try:
            payload = client.sessions(self.token)
            snapshot = normalize_sessions(payload)
        except ApiError as exc:
            if exc.code == 'bad_token':
                self._reject_device_token()
                return None
            if exc.code == 'upgrade_required':
                self.enter_update_required({'min_supported': exc.min_supported})
                return None
            if not self.offline:
                LOG.warning('session poll failed: %s', exc)
            self._set_offline(True)
            return None
        except NetworkError as exc:
            if not self.offline:
                LOG.warning('session poll failed: %s', exc)
            self._set_offline(True)
            return None
        self._set_offline(False)
        self._auto_stop_ended_session(snapshot)
        sessions = snapshot['sessions']
        selected = sessions[0] if len(sessions) == 1 else None
        candidate = (selected is not None and selected['phase'] == 'running'
                     and self.job is None and self.state in ('listing', 'capturing'))
        allowed = candidate and self._capture_allowed(selected)
        notice = self._presence_notice_for(selected) if candidate and not allowed else ''
        snapshot['presence_notice'] = notice
        self.sessions_updated.emit(snapshot)
        if selected is None:
            self._auto_attempted_session_id = None
        stopped = bool(selected and selected['session_id'] == self.stopped_session_id)
        self._update_local_presence_notice('' if stopped and connect_id is None else notice)
        if allowed:
            self._maybe_connect(selected, connect_id)
        return snapshot

    def _maybe_connect(self, selected, connect_id):
        session_id = selected['session_id']
        stopped = session_id == self.stopped_session_id
        automatic = config_mod.auto_connect_enabled(self.store)
        # A queued click must only start the session the user saw.
        if connect_id is not None:
            if session_id == connect_id and (not automatic or stopped):
                self.do_start_capture(selected)
            return
        if stopped or not automatic:
            return
        if selected.get('activation') == 'auto':
            if self.auto_reconnect.ready(session_id):
                self.auto_reconnect.attempted()
                self.do_start_capture(selected)
        elif self._auto_attempted_session_id != session_id:
            self._auto_attempted_session_id = session_id
            self.do_start_capture(selected)

    def _presence_matches_session(self, state, session):
        if state.get('state') != 'joined':
            return False
        meeting_id = state.get('meeting_id')
        if not isinstance(meeting_id, str) or not meeting_id:
            return False
        return meeting_id == session.get('vc_meeting_id')

    def _capture_allowed(self, session_item):
        return self._gate_cause(session_item) is None

    def _gate_cause(self, session_item):
        """Why capture is blocked for ``session_item``; ``None`` when allowed."""
        snapshot = self._refresh_local_state()
        if self._legacy_presence:
            return None if snapshot.get('state') == 'joined' else 'local_state'
        if not self._presence_matches_session(snapshot, session_item):
            return 'local_state'
        if self.presence_reporter.is_confirmed(
                'joined', snapshot.get('meeting_id')):
            return None
        return 'unconfirmed'

    def _presence_notice_for(self, session_item):
        snapshot = self._refresh_local_state()
        state = snapshot.get('state')
        if state == 'joined':
            if not self._presence_matches_session(snapshot, session_item):
                if not session_item.get('vc_meeting_id'):
                    return '服务端会话缺少会议标识，无法确认本机是否在会'
                return '本机当前会议与目标会议不一致，未自动上线'
            if not self._legacy_presence and not self.presence_reporter.is_confirmed(
                    'joined', snapshot.get('meeting_id')):
                return '本机会议状态尚未同步到服务器，等待重试'
            return ''
        if state == 'left':
            return '本机已离开会议，未自动上线'
        reason = snapshot.get('reason') or ''
        if reason in ('log_missing', 'no_logs'):
            return '未找到本机飞书会议日志，无法确认是否在会'
        if reason in ('layer_mismatch', 'layer_timing', 'conflicting_cycles'):
            return '本机会议日志证据冲突，无法确认是否在会'
        if reason in ('log_gap', 'incomplete'):
            return '本机会议日志断档，无法确认是否在会'
        if reason == 'error':
            return '本机会议状态检测异常，无法确认是否在会'
        return '无法确认本机是否在目标会议，未自动上线'

    def _update_local_presence_notice(self, message):
        if message == self._last_presence_notice:
            return
        self._last_presence_notice = message
        self.local_presence_notice.emit(message)

    def _enforce_local_capture_gate(self):
        job = self.job
        if job is None or job.finished:
            return
        session = self.capture_session
        cause = 'no_session' if session is None else self._gate_cause(session)
        if cause is not None:
            self._stop_for_gate(cause)

    def _stop_for_gate(self, cause):
        job = self.job
        if job is not None and self._gate_stop_job is not job:
            self._gate_stop_job = job
            self._log_gate_stop(cause)
        self.do_stop_capture()

    def _log_gate_stop(self, cause):
        state = self.local_state
        facts = self.presence_reporter.diagnostics()
        LOG.info('local gate stop seq=%d cause=%s state=%s reason=%s detail=%s '
                 'confirmed=%s confirm_age_s=%s failures=%s',
                 next_event_seq(), cause, state.get('state'), state.get('reason'),
                 state.get('detail'), facts.get('confirmed'),
                 facts.get('confirm_age_s'), facts.get('failures'))

    def _auto_stop_ended_session(self, snapshot):
        """会话联动（STATE_MACHINES v2）：采集中的会话不再 running 时干净停止。

        paused（owner 离会）同样停传；恢复 running 后由用户手动重新开始
        （已定 2026-11-16：不自动重录）。
        """
        job = self.job
        if job is None or job.finished:
            return
        if len(snapshot.get('sessions', [])) != 1:
            job.request_stop()
            return
        live = [s for s in snapshot.get('sessions', [])
                if s['phase'] == 'running' and s['session_id'] == job.session_id]
        if not live:
            job.request_stop()
            return
        if not self._capture_allowed(live[0]):
            job.request_stop()

    def do_logout(self):
        if self.capturing:
            return
        if self.client is None:
            self._connect()
        client = self.client
        assert client is not None
        if self.token is not None:
            try:
                client.logout(self.token)
            except (ApiError, NetworkError):
                pass
        config_mod.clear_device_token(self.store)
        self._clear_notifications_state()
        self.stop_presence()
        self.token = None
        self._start_login()

    def _reject_device_token(self):
        LOG.warning('device token rejected; returning to login')
        self.do_stop_capture()
        config_mod.clear_device_token(self.store)
        self._clear_notifications_state()
        self.token = None
        self.stop_presence()
        self._start_login()

    def _configure_presence_transport(self):
        if (self.token is None or self.client is None or
                self.state == 'update_required'):
            return
        if (self._presence_bound_token == self.token and
                self._presence_bound_client is self.client):
            return
        self._presence_bound_token = self.token
        self._presence_bound_client = self.client
        self.presence_reporter.set_transport(self.client, self.token)
        snapshot = self._refresh_local_state()
        self.presence_reporter.update(snapshot.get('state'),
                                      snapshot.get('meeting_id'))

    def do_presence_tick(self):
        if (self.token is None or self.client is None or
                self.state == 'update_required'):
            return None
        self._configure_presence_transport()
        result = self.presence_reporter.tick()
        self._enforce_local_capture_gate()
        if result is None:
            return None
        if result['state'] == 'bad_token':
            self._reject_device_token()
            return result
        if result['state'] == 'upgrade_required':
            self.presence_reporter.clear()
            self._presence_bound_token = None
            self._presence_bound_client = None
            self.enter_update_required({'min_supported': result.get('min_supported')})
            return result
        if result['state'] == 'sent' and result.get('confirmed_changed'):
            state, meeting_id = result.get('confirmed') or (None, None)
            if state == 'joined':
                self.presence_confirmed.emit(
                    {'state': state, 'meeting_id': meeting_id})
        return result

    # -- desktop notifications (T78) -------------------------------------------

    def do_set_notifications_paused(self, enabled):
        enabled = bool(enabled)
        config_mod.save_notification_paused(self.store, enabled)
        self.notification_pause_changed.emit(enabled)
        return enabled

    def _clear_notifications_state(self):
        config_mod.clear_notification_cursor(self.store)
        self.notification_store.clear()

    def _disable_notifications(self, reason):
        if self._notifications_supported:
            self._notifications_supported = False
            LOG.info('desktop notifications disabled: %s', reason)

    def _handle_notification_auth_error(self, exc):
        if exc.code == 'bad_token':
            self._reject_device_token()
            return True
        if exc.code == 'upgrade_required':
            self.enter_update_required({'min_supported': exc.min_supported})
            return True
        return False

    def do_poll_notifications(self):
        """Pull the desktop notification feed, updating dedupe state and cursor."""
        if self.token is None or not self._notifications_supported:
            return None
        if self.client is None:
            self._connect()
        client = self.client
        assert client is not None
        token = self.token
        after = config_mod.notification_cursor(self.store)
        retried_bad_cursor = False
        popped_all: list[dict] = []
        paused = config_mod.notification_paused(self.store)
        for _page in range(notifications_mod.MAX_PAGES_PER_POLL):
            requested_after = after
            try:
                payload = client.notifications(
                    token, after=after,
                    limit=notifications_mod.DEFAULT_PAGE_LIMIT)
            except ApiError as exc:
                if self._handle_notification_auth_error(exc):
                    return None
                if exc.status == 404:
                    self._disable_notifications('server endpoint unavailable')
                    return None
                bad_cursor = exc.status == 400 or exc.code == 'bad_message'
                if bad_cursor and after is not None and not retried_bad_cursor:
                    retried_bad_cursor = True
                    after = None
                    config_mod.clear_notification_cursor(self.store)
                    continue
                if bad_cursor:
                    self._disable_notifications('invalid notification cursor')
                    return None
                if not self.offline:
                    LOG.warning('notification poll failed: %s', exc)
                return None
            except NetworkError as exc:
                if not self.offline:
                    LOG.warning('notification poll failed: %s', exc)
                return None

            raw_events = payload.get('notifications')
            if not isinstance(raw_events, list):
                LOG.warning('notification payload missing list')
                return None
            events: list[dict] = []
            for item in raw_events:
                event = notifications_mod.normalize_notification(item)
                if event is not None:
                    events.append(event)
            last_cursor = None
            for event in events:
                cursor = event.get('cursor')
                if isinstance(cursor, str) and cursor:
                    last_cursor = cursor
            next_cursor = payload.get('next_cursor')
            if not isinstance(next_cursor, str) or not next_cursor:
                next_cursor = last_cursor
            page_popped: list[dict] = []
            for event in events:
                if self.notification_store.add(event):
                    if event['popup'] and not paused:
                        page_popped.append(event)
            self.notification_store.persist()
            if next_cursor:
                config_mod.save_notification_cursor(self.store, next_cursor)
                after = next_cursor
            for event in page_popped:
                self.notification_popup.emit(event)
                popped_all.append(event)
            if len(raw_events) < notifications_mod.DEFAULT_PAGE_LIMIT:
                break
            if after is None or after == requested_after:
                break
        return popped_all

    # -- passive diagnostics (T73-T75) -----------------------------------------

    def _emit_diagnostics_changed(self):
        self.diagnostics_changed.emit(
            self.diagnostics.enabled, self.diagnostics.has_exportable())

    def do_set_diagnostics(self, enabled):
        """Enable/disable passive diagnosis; returns the resulting state."""
        changed = False
        try:
            if enabled and not self.diagnostics.enabled:
                self.diagnostics.start()
                changed = True
                job = self.job
                if job is not None and not job.finished:
                    self.diagnostics.capture_started(str(job.session_id or ''), mic=True)
                    self.diagnostics.record_stats(job.stats())
            elif not enabled and self.diagnostics.enabled:
                self.diagnostics.stop()
                changed = True
            elif not enabled:
                config_mod.save_diagnostics_enabled(self.store, False)
        except OSError:
            LOG.exception('cannot change diagnostic mode')
            self._emit_diagnostics_changed()
            return self.diagnostics.enabled
        if changed:
            LOG.info('diagnostic mode %s', 'enabled' if self.diagnostics.enabled else 'disabled')
        self._emit_diagnostics_changed()
        return self.diagnostics.enabled

    def do_mark_heard(self):
        return self.diagnostics.mark_heard()

    def do_export_diagnostics(self, destination):
        return self.diagnostics.export(destination)

    def close_diagnostics(self):
        self.diagnostics.close_for_exit()
        self._emit_diagnostics_changed()

    # -- capture (G5) -----------------------------------------------------------

    def _default_job(self, args, out_root):
        from .capture import CaptureJob
        return CaptureJob(args, out_root=out_root)

    def do_start_capture(self, session_item):
        if self.quitting:
            return None
        if self.state == 'update_required':
            LOG.warning('capture start rejected: client update required')
            return None
        if self.job is not None and not self.job.finished:
            return None
        if session_item.get('phase') != 'running':
            return None
        args = session_item.get('recorder_command_args')
        if not isinstance(args, dict) or not args.get('session'):
            return None
        if not self._capture_allowed(session_item):
            return None
        if not self.check_permissions():
            return None
        self._permissions_stop_pending = False
        self._last_permission_check = time.monotonic()
        args = dict(args)
        args['mic'] = True  # fixed client behavior; no user-facing switch
        factory = self.job_factory or self._default_job
        out_root = self.capture_out_root or platforms.capture_root()
        job = factory(args, out_root)
        if self.quitting:
            return None
        self.job = job
        self.capture_session = dict(session_item)
        self._update_local_presence_notice('')
        self.diagnostics.capture_started(args['session'], mic=True)
        try:
            job.start()
        except Exception:  # noqa: BLE001  (capture setup can fail on local permissions)
            LOG.exception('capture startup failed')
            self.job = None
            self.capture_session = None
            self.diagnostics.capture_finished(
                args['session'], {'exit_code': 3,
                                   'error': '连接失败，请检查系统权限'})
            self.capture_finished.emit({'error': '连接失败，请检查系统权限'})
            return None
        # A quit request can arrive while the worker is starting the job.
        if self.quitting:
            job.request_stop()
            return job
        if session_item['session_id'] == self.stopped_session_id:
            self._set_stopped_session('')
            self._auto_attempted_session_id = session_item['session_id']
        LOG.info('capture started')
        self._enter('capturing')
        self.capture_started.emit(session_item)
        if (session_item.get('activation') == 'auto'
                and self._auto_notified_session_id != session_item['session_id']):
            self._auto_notified_session_id = session_item['session_id']
            self.auto_online_started.emit(session_item)
        return job

    def _start_local_presence(self):
        if self._legacy_presence or self._presence_started:
            return
        starter = getattr(self.local_presence, 'start', None)
        if callable(starter):
            setter = getattr(self.local_presence, 'set_on_change', None)
            if callable(setter):
                setter(self._on_local_presence_change)
            starter()
            self._presence_started = True
        self._refresh_local_state()

    def _refresh_local_state(self):
        if self._legacy_presence:
            allowed = bool(self.local_presence())
            self.local_state = {
                'state': 'joined' if allowed else 'unknown',
                'meeting_id': None,
                'reason': 'legacy' if allowed else 'legacy_absent',
            }
        else:
            snapshot = getattr(self.local_presence, 'snapshot', None)
            if callable(snapshot):
                value = snapshot()
                if isinstance(value, dict):
                    self.local_state = dict(value)
        state = self.local_state
        self.presence_reporter.update(state.get('state'),
                                      state.get('meeting_id'))
        return dict(state)

    def _on_local_presence_change(self, snapshot):
        self.local_state = dict(snapshot)
        if self.job is not None and not self.job.finished:
            if not self._presence_matches_session(snapshot, self.capture_session or {}):
                self._stop_for_gate('local_state')
        self.presence_reporter.update(snapshot.get('state'),
                                      snapshot.get('meeting_id'))
        self.local_presence_changed.emit(dict(snapshot))

    def _local_presence_joined(self):
        if self._legacy_presence:
            return bool(self.local_presence())
        state = self._refresh_local_state()
        return state.get('state') == 'joined'

    def stop_presence(self):
        if not self._legacy_presence:
            stopper = getattr(self.local_presence, 'stop', None)
            if callable(stopper):
                stopper()
            self._presence_started = False
        self.presence_reporter.clear()
        self._presence_bound_token = None
        self._presence_bound_client = None
        self._last_presence_notice = ''
        self.capture_session = None

    def _set_stopped_session(self, session_id):
        self.stopped_session_id = session_id
        self.stopped_session_changed.emit(session_id)
        try:
            self.store.set(config_mod.KEY_STOPPED_SESSION, session_id)
        except OSError:
            LOG.warning('could not persist session stop preference', exc_info=True)

    def do_user_disconnect(self):
        # Only an explicit user action opts out. Gate loss, exit and transport
        # errors must leave the automatic retry policy intact.
        job = self.job
        if job is None:
            return
        try:
            if config_mod.auto_connect_enabled(self.store):
                self._set_stopped_session(job.session_id)
        finally:
            job.request_stop()

    def do_stop_capture(self):
        job = self.job
        if job is not None and not job.finished:
            job.request_stop()

    def poll_capture_stats(self):
        job = self.job
        if job is None:
            return None
        if (self.permissions is not None and not job.finished
                and not self._permissions_stop_pending
                and time.monotonic() - self._last_permission_check >= 5):
            self._last_permission_check = time.monotonic()
            if not self.check_permissions():
                self._permissions_stop_pending = True
                job.request_stop()
        stats = job.stats()
        self._enforce_local_capture_gate()
        self.diagnostics.record_stats(stats)
        if any(source.get('connected') for source in stats.get('sources', {}).values()):
            self.auto_reconnect.connected()
        self.capture_stats.emit(stats)
        if job.finished:
            result = job.result
            if self._permissions_stop_pending:
                result = dict(result or {}, permission_blocked=True)
            LOG.info('capture finished exit_code=%s',
                     result.get('exit_code') if isinstance(result, dict) else result)
            self.diagnostics.capture_finished(str(job.session_id or ''), result or {})
            self._emit_diagnostics_changed()
            self.job = None
            self.capture_session = None
            if self.token is not None and self.state != 'update_required':
                self._enter('listing')
            self.capture_finished.emit(result)
        return stats

    # -- helpers --------------------------------------------------------------

    def _connect(self):
        self.client = self.client_factory()

    def _enter(self, state):
        self.state = state
        self.page_changed.emit(state)

    def _set_offline(self, value):
        if value != self.offline:
            self.offline = value
            LOG.info('network %s', 'offline' if value else 'online')
            self.offline_changed.emit(value)

    def enter_update_required(self, info=None):
        """Enter the forced-update state once; capture keeps running if active."""
        info = dict(info or {})
        if self.state == 'update_required':
            if self.update_info is None:
                self.update_info = info
            return self.update_info
        self.update_info = info
        LOG.warning('client update required: %s', info)
        self._set_offline(False)
        self._enter('update_required')
        self.update_required.emit(info)
        return info

    # -- async wrappers (UI threads; queued back via signals) -----------------

    def run_async(self, work):
        def guarded():
            with self._worker_lock:
                try:
                    work()
                except Exception:  # noqa: BLE001  (worker thread; UI stays alive)
                    LOG.exception('background task failed')
        threading.Thread(target=guarded, daemon=True).start()


class MainWindow(QMainWindow):
    def __init__(self, controller: Controller, *, updater=None, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.setWindowTitle('会参谋')
        self.setWindowIcon(brand_icon())
        self.setFixedSize(WINDOW_WIDTH, WINDOW_HEIGHT)
        self._hidden_to_tray = False
        self._quit_pending = False
        self._quitting = False
        self._quit_ticks = 0
        self._apply_pending = False
        self._frozen = bool(getattr(sys, 'frozen', False))
        self._available_decision = None
        self._pending_recommended = None
        self._download_decision = None
        self._ready_decision = None
        self._manual_check = False
        self._checking_updates = False
        self._update_failure_stage = None
        self._recommended_dialog = None
        self._force_dialog = None
        self._download_dialog = None
        self.binding_dialog = None
        self.permissions_dialog = None
        self.updater = updater if updater is not None else Updater(
            controller.store, __version__, parent=self)
        self._app = _qt_app()
        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)
        self.settings_dialog = SettingsDialog(self)
        self.settings_dialog.finished.connect(
            lambda _code: self.controller.do_close_settings())
        self.settings_page = self.settings_dialog.page
        self.login_page = LoginPage()
        self.dashboard_page = DashboardPage()
        for page in (self.login_page, self.dashboard_page):
            self.stack.addWidget(page)
        self.settings_page.auto_checkbox.setChecked(
            config_mod.load_state(controller.store)['auto_connect'])
        self.settings_page.auto_start_checkbox.setChecked(
            config_mod.auto_start_enabled(controller.store))
        self.settings_page.notifications_checkbox.setChecked(
            not config_mod.notification_paused(controller.store))
        self.dashboard_page.set_auto_connect(
            config_mod.load_state(controller.store)['auto_connect'])

        self._login_timer = QTimer(self)
        self._login_timer.setInterval(LOGIN_POLL_INTERVAL_MS)
        self._login_timer.timeout.connect(self._tick_login)
        self._session_timer = QTimer(self)
        self._session_timer.setInterval(SESSION_POLL_INTERVAL_MS)
        self._session_timer.timeout.connect(self._poll_sessions)
        self._stats_timer = QTimer(self)
        self._stats_timer.setInterval(CAPTURE_STATS_INTERVAL_MS)
        self._stats_timer.timeout.connect(self.controller.poll_capture_stats)
        self._presence_timer = QTimer(self)
        self._presence_timer.setInterval(PRESENCE_TICK_INTERVAL_MS)
        self._presence_timer.timeout.connect(self._tick_presence)

        self._quit_timer = QTimer(self)
        self._quit_timer.setInterval(100)
        self._quit_timer.timeout.connect(self._poll_quit)

        self.tray = TrayIcon(self)
        self.tray.open_requested.connect(self._show_from_tray)
        self.tray.connect_requested.connect(self._tray_connect)
        self.tray.disconnect_requested.connect(self.controller.do_user_disconnect)
        self.tray.settings_requested.connect(self._tray_settings)
        self.tray.update_requested.connect(self._on_update_action)
        self.tray.quit_requested.connect(self._tray_quit)
        self.popup_manager = PopupManager(self)
        self.popup_manager.activated.connect(self._show_from_tray)
        self.dashboard_page.visual_state_changed.connect(self._on_visual_state)
        controller.notification_popup.connect(
            self.popup_manager.show_notification)
        controller.notification_pause_changed.connect(
            self._on_notification_pause_changed)
        if self._app is not None:
            self._app.setQuitOnLastWindowClosed(False)
            self._app.installEventFilter(self)

        self.updater.available.connect(self._on_update_available)
        self.updater.progress.connect(self._on_update_progress)
        self.updater.ready.connect(self._on_update_ready)
        self.updater.failed.connect(self._on_update_failed)
        self.updater.state_changed.connect(self._on_updater_state)
        self._sync_tray_update()
        self._update_timer = QTimer(self)
        self._update_timer.setInterval(UPDATE_CHECK_INTERVAL_MS)
        self._update_timer.timeout.connect(self._check_updates)
        if self._frozen:
            self._update_timer.start()
            QTimer.singleShot(UPDATE_CHECK_DELAY_MS, self._check_updates)

        controller.page_changed.connect(self._on_page_changed)
        controller.login_started.connect(
            lambda start: self.login_page.show_login(start['login_url']))
        controller.login_status.connect(self.login_page.set_status)
        controller.binding_conflict.connect(self._show_binding_conflict)
        controller.binding_conflict_failed.connect(self._on_binding_conflict_failed)
        controller.binding_conflict_closed.connect(self._close_binding_conflict)
        controller.local_presence_changed.connect(self._on_local_presence_changed)
        controller.presence_confirmed.connect(self._on_presence_confirmed)
        controller.local_presence_notice.connect(self._on_local_presence_notice)
        controller.stopped_session_changed.connect(self.dashboard_page.set_stopped_session)
        self.dashboard_page.set_stopped_session(controller.stopped_session_id)
        controller.sessions_updated.connect(self.dashboard_page.update_sessions)
        controller.offline_changed.connect(self.dashboard_page.set_offline)
        controller.capture_started.connect(self.dashboard_page.start_run)
        controller.auto_online_started.connect(lambda session: self.tray.tray.showMessage(
            '会参谋', '已自动上线《' + str(session.get('title') or session['meeting_no']) + '》'))
        controller.capture_stats.connect(self.dashboard_page.update_stats)
        controller.capture_finished.connect(self._on_capture_finished)
        controller.update_required.connect(self._on_update_required)
        controller.diagnostics_changed.connect(self._on_diagnostics_changed)
        self.settings_page.saved.connect(self._save_server)
        self.settings_page.logout_clicked.connect(
            lambda: controller.run_async(controller.do_logout))
        self.settings_page.diagnostics_toggled.connect(
            self._toggle_diagnostics)
        self.settings_page.heard_clicked.connect(self._on_heard_remote_audio)
        self.settings_page.export_clicked.connect(self._export_diagnostics)
        self.settings_page.permissions_clicked.connect(self._open_permissions)
        self.login_page.regenerate.connect(
            lambda: controller.run_async(controller.do_start_login))
        self.dashboard_page.settings_button.clicked.connect(self._tray_settings)
        self.dashboard_page.connect_clicked.connect(self._start_capture)
        self.dashboard_page.disconnect_clicked.connect(self.controller.do_user_disconnect)
        if controller.permissions is not None:
            self.permissions_dialog = PermissionsDialog(controller.permissions, self)
            self.permissions_dialog.prepared.connect(self._permissions_ready)
            controller.permissions_required.connect(self._on_permissions_required)
            self.settings_page.permissions_button.setVisible(True)
        self._on_diagnostics_changed(
            controller.diagnostics.enabled, controller.diagnostics.has_exportable())

    def _tick_presence(self):
        self.controller.run_async(self.controller.do_presence_tick)

    def _on_local_presence_changed(self, snapshot):
        self.controller.run_async(self.controller.do_presence_tick)

    def _on_presence_confirmed(self, snapshot):
        if (snapshot.get('state') == 'joined' and
                self.controller.state in ('listing', 'capturing')):
            self._poll_sessions()

    def _on_local_presence_notice(self, message):
        if not message or self.controller.quitting:
            return
        if self.controller.state in ('listing', 'capturing'):
            self.tray.tray.showMessage('会参谋', message)

    def _show_binding_conflict(self, bound_device):
        if self.binding_dialog is None:
            dialog = BindingConflictDialog(bound_device, self)
            dialog.confirm.connect(self._confirm_binding_conflict)
            dialog.cancel.connect(self._cancel_binding_conflict)
            dialog.finished.connect(lambda _code: self._clear_binding_dialog(dialog))
            self.binding_dialog = dialog
        else:
            name = bound_device.get('name') or '另一台电脑'
            self.binding_dialog.bound_device_name = name
            self.binding_dialog.message_label.setText(
                f'该账号已绑定「{name}」。\n是否移除旧电脑并绑定本机？')
        self.binding_dialog.set_busy(False)
        self.binding_dialog.set_status('')
        self.binding_dialog.show()
        self._activate_foreground()
        self.binding_dialog.raise_()
        self.binding_dialog.activateWindow()

    def _confirm_binding_conflict(self):
        if self.binding_dialog is not None:
            self.binding_dialog.set_busy(True)
            self.binding_dialog.set_status('正在移除旧电脑…')
        self.controller.run_async(self.controller.do_replace_device)

    def _cancel_binding_conflict(self):
        self.controller.do_cancel_binding_conflict()
        self._close_binding_conflict()

    def _on_binding_conflict_failed(self, message):
        if self.binding_dialog is not None:
            self.binding_dialog.set_busy(False)
            self.binding_dialog.set_status(message)

    def _close_binding_conflict(self):
        if self.binding_dialog is not None:
            dialog = self.binding_dialog
            self.binding_dialog = None
            dialog.close()

    def _clear_binding_dialog(self, dialog):
        if self.binding_dialog is dialog:
            self.binding_dialog = None

    def _on_diagnostics_changed(self, enabled, has_exportable):
        self.settings_page.set_diagnostics(
            enabled=enabled, has_export=has_exportable)

    def _toggle_diagnostics(self, enabled):
        result = self.controller.do_set_diagnostics(enabled)
        if enabled and not result:
            LOG.warning('diagnostic mode could not be enabled')
            self._on_diagnostics_changed(
                self.controller.diagnostics.enabled,
                self.controller.diagnostics.has_exportable())
            QMessageBox.warning(self, '诊断模式', '无法开启诊断模式，请检查磁盘权限。')

    def _on_heard_remote_audio(self):
        if not self.controller.do_mark_heard():
            self.dashboard_page.set_error('请先开启诊断模式')
            return
        self.dashboard_page.set_error('')

    def _export_diagnostics(self):
        default = self.controller.diagnostics.default_export_path()
        filename, _selected = QFileDialog.getSaveFileName(
            self, '导出诊断包', str(default), 'ZIP (*.zip)')
        if not filename:
            return
        try:
            result = self.controller.do_export_diagnostics(filename)
        except Exception:  # noqa: BLE001 - keep the UI alive and explain
            LOG.exception('diagnostic export failed')
            QMessageBox.warning(self, '导出诊断包', '导出失败，请稍后重试。')
            return
        QMessageBox.information(self, '导出诊断包',
                                f'诊断包已保存到：\n{result}')

    def _open_permissions(self):
        if self.permissions_dialog is not None and self.controller.permissions is not None:
            self._activate_foreground()
            self.permissions_dialog.present(dict(
                self.controller.permissions.snapshot(),
                screen_rejected=self.controller._screen_permission_rejected))

    def _on_permissions_required(self, snapshot):
        if self.controller.quitting or self.permissions_dialog is None:
            return
        self.dashboard_page.set_error('缺少系统权限，请完成授权')
        self._activate_foreground()
        self.permissions_dialog.present(snapshot)

    def _permissions_ready(self):
        self.dashboard_page.set_error('')
        self.controller.run_async(self.controller.do_permissions_ready)

    def showEvent(self, event):
        super().showEvent(event)
        # Size the whole window including native decorations.
        frame = self.frameGeometry()
        client = self.geometry()
        self.setFixedSize(
            WINDOW_WIDTH - max(0, frame.width() - client.width()),
            WINDOW_HEIGHT - max(0, frame.height() - client.height()))

    def closeEvent(self, event):
        """Closing the main window keeps login, discovery and capture alive."""
        if self._quitting:
            if self._app is not None:
                self._app.removeEventFilter(self)
            event.accept()
            return
        event.ignore()
        self.settings_dialog.hide()
        if platforms.minimize_to_tray() and not self.tray.ensure_visible():
            # Keep a taskbar entry when the notification area is unavailable.
            self._hidden_to_tray = False
            platforms.restore_taskbar_presence(self)
            self.showMinimized()
            return
        LOG.info('window hidden; connection unchanged')
        self.hide()
        self._after_hide()

    def eventFilter(self, obj, event):
        """Dock Quit / Cmd+Q share the tray's unconditional clean exit."""
        if (obj is self._app and event.type() == QEvent.Type.Quit and
                not self._quitting):
            if not self._request_quit():
                return True
            self._prepare_exit()
        if (event.type() == QEvent.Type.Show and isinstance(obj, QWidget)
                and obj.isWindow()
                and obj.windowType() not in SKIP_TASKLESS_TYPES):
            platforms.hide_from_taskbar(obj)
        return super().eventFilter(obj, event)

    def _after_hide(self):
        self._hidden_to_tray = True
        self._show_tray_hint_once()

    def _on_visual_state(self, state):
        self.tray.set_state(**state)

    def _on_notification_pause_changed(self, paused):
        self.settings_page.notifications_checkbox.setChecked(not paused)

    def _activate_foreground(self):
        if QApplication.platformName() == 'cocoa':
            platforms.activate_application()

    def _show_from_tray(self):
        if self.controller.quitting:
            return
        self._hidden_to_tray = False
        self._activate_foreground()
        self.showNormal()
        self.activateWindow()
        self.raise_()

    def _show_tray_hint_once(self):
        store = self.controller.store
        if config_mod.tray_hint_shown(store):
            return
        if self.tray.show_hint():
            config_mod.mark_tray_hint_shown(store)

    def _tray_connect(self):
        session = self.dashboard_page.session
        if session is not None and not self.controller.capturing:
            self._start_capture(session)

    def _tray_settings(self):
        self.controller.do_edit_server()

    def _tray_quit(self):
        if self._request_quit():
            self._close_and_quit()

    # -- updates --------------------------------------------------------------

    def _check_updates(self, manual=False):
        LOG.info('update check requested source=%s state=%s checking=%s quitting=%s',
                 'manual' if manual else 'automatic', self.updater.state,
                 self._checking_updates, self.controller.quitting)
        if self.controller.quitting:
            return
        if self._checking_updates:
            LOG.info('update check merged with active request manual=%s', manual)
            self._manual_check = self._manual_check or manual
            return
        if not self.updater.start_check():
            if manual:
                QMessageBox.information(self, '检查更新',
                                        '更新任务正在进行，请稍候')
            return
        self._manual_check = manual
        self._checking_updates = True
        self._sync_tray_update()

    def _on_updater_state(self, state):
        if self.controller.quitting:
            return
        if state in ('idle', 'available', 'failed'):
            self._checking_updates = False
        self._sync_tray_update()
        if state == 'idle' and self._manual_check:
            self._manual_check = False
            QMessageBox.information(self, '检查更新',
                                    f'已是最新版本（{__version__}）。')

    def _sync_tray_update(self):
        if self._checking_updates:
            self.tray.set_update('正在检查更新…', enabled=False)
            return
        state = self.updater.state
        if state == 'downloading':
            self.tray.set_update('正在下载更新…', enabled=False)
        elif state == 'ready':
            self.tray.set_update('重启以完成更新', enabled=True)
        elif self.controller.state == 'update_required':
            self.tray.set_update('需要更新', enabled=True)
        elif state == 'available':
            version = (self._available_decision or {}).get('version')
            self.tray.set_update(
                f'发现新版本 (v{__version__} -> v{version})'
                if version else '发现新版本', enabled=True)
        elif state == 'failed':
            label = {'check': '检查更新失败', 'download': '下载更新失败',
                     'prepare': '更新安装准备失败'}.get(
                         self._update_failure_stage or '', '更新失败')
            self.tray.set_update(f'{label}，点击重试', enabled=True)
        else:
            self.tray.set_update(f'检查更新（v{__version__}）', enabled=True)

    def _on_update_action(self):
        LOG.info('update menu action state=%s failure_stage=%s',
                 self.updater.state, self._update_failure_stage)
        if self.updater.state == 'failed' and self._update_failure_stage == 'check':
            self._check_updates(manual=True)
            return
        if self.updater.state == 'ready':
            self._apply_update()
        elif self.updater.state == 'downloading':
            return
        elif self.controller.state == 'update_required':
            self._maybe_show_forced_dialog()
        elif self._available_decision is not None:
            self._show_recommended(self._available_decision)
        else:
            self._check_updates(manual=True)

    def _on_update_available(self, decision):
        if self.controller.quitting:
            return
        self._manual_check = False
        self._checking_updates = False
        self._available_decision = decision
        self._sync_tray_update()
        kind = decision.get('kind')
        if kind == KIND_FORCED:
            already_required = self.controller.state == 'update_required'
            self.controller.enter_update_required({
                'min_supported': decision.get('min_supported'),
                'version': decision.get('version'),
                'notes_url': decision.get('notes_url'),
            })
            if already_required:
                self._maybe_show_forced_dialog()
        elif kind == KIND_RECOMMENDED:
            if self.controller.capturing:
                self._pending_recommended = decision
            else:
                self._show_recommended(decision)

    def _on_update_required(self, info):
        if self.controller.quitting:
            return
        self._sync_tray_update()
        if self._frozen and self.updater.state == 'idle':
            self._check_updates()
        self._maybe_show_forced_dialog()

    def _maybe_show_forced_dialog(self):
        if self.controller.capturing or self.controller.quitting:
            return
        if self.controller.state != 'update_required':
            return
        self._show_forced_dialog()

    def _show_forced_dialog(self, *, can_download=None):
        decision = self._available_decision or {}
        info = self.controller.update_info or {}
        version = decision.get('version') or info.get('version')
        min_supported = (info.get('min_supported') or
                         decision.get('min_supported') or '?')
        notes_url = (decision.get('notes_url') or info.get('notes_url')
                     or RELEASES_URL)
        if can_download is None:
            can_download = bool(decision.get('asset'))
        if self._force_dialog is not None:
            shown_download = self._force_dialog.update_button.isVisibleTo(
                self._force_dialog)
            if shown_download == can_download:
                return
            self._force_dialog.allow_close()
            self._force_dialog.reject()
            self._force_dialog = None
        dialog = ForcedDialog(min_supported, version=version,
                              can_download=can_download,
                              notes_url=notes_url, parent=self)
        dialog.update_requested.connect(self._on_forced_update_clicked)
        dialog.quit_requested.connect(self._tray_quit)
        dialog.finished.connect(lambda _code: self._clear_force_dialog(dialog))
        self._force_dialog = dialog
        dialog.show()
        self._activate_foreground()
        dialog.raise_()
        dialog.activateWindow()

    def _clear_force_dialog(self, dialog):
        if self._force_dialog is dialog:
            self._force_dialog = None

    def _on_forced_update_clicked(self):
        if self.updater.state == 'ready':
            self._apply_update()
            return
        decision = self._available_decision
        if decision and decision.get('asset'):
            self._start_download(decision)
        else:
            self._check_updates(manual=True)

    def _show_recommended(self, decision):
        if self._recommended_dialog is not None:
            return
        dialog = RecommendedDialog(decision.get('version', ''),
                                   notes_url=decision.get('notes_url') or '',
                                   parent=self)
        dialog.update_requested.connect(
            lambda: self._start_download(decision))
        dialog.deferred.connect(lambda: self._defer_update(decision))
        dialog.finished.connect(
            lambda _code: self._clear_recommended_dialog(dialog))
        self._recommended_dialog = dialog
        dialog.show()
        self._activate_foreground()

    def _clear_recommended_dialog(self, dialog):
        if self._recommended_dialog is dialog:
            self._recommended_dialog = None

    def _defer_update(self, decision):
        self.updater.defer(decision)

    def _start_download(self, decision):
        asset = decision.get('asset') if decision else None
        if not asset:
            url = decision.get('notes_url') if decision else ''
            if url:
                QDesktopServices.openUrl(QUrl(url))
            return
        self._download_decision = decision
        self._close_recommended_dialog()
        self._close_force_dialog()
        self._close_download_dialog()
        dialog = DownloadDialog(decision.get('version', ''), parent=self)
        self._download_dialog = dialog
        dialog.show()
        self._activate_foreground()
        if not self.updater.start_download(decision):
            self._close_download_dialog()
            QMessageBox.information(self, '更新', '更新任务正在进行，请稍候')

    def _on_update_progress(self, received, total):
        if self._download_dialog is not None:
            self._download_dialog.set_progress(received, total)

    def _on_update_ready(self, result):
        self._close_download_dialog()
        decision = result.get('decision') or self._download_decision or {}
        self._ready_decision = decision
        self._sync_tray_update()
        if self.controller.quitting:
            return
        if decision.get('kind') == KIND_FORCED or \
                self.controller.state == 'update_required':
            self._apply_update()
            return
        answer = QMessageBox.question(
            self, '更新已下载', '更新已下载，现在重启以完成安装？',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes)
        if answer == QMessageBox.StandardButton.Yes:
            self._apply_update()

    def _on_update_failed(self, payload):
        self._close_download_dialog()
        stage = payload.get('stage')
        self._update_failure_stage = stage
        LOG.error('update failure received stage=%s manual=%s current=%s target=%s error=%s',
                  stage, self._manual_check, __version__,
                  (payload.get('decision') or {}).get('version'), payload.get('error'))
        if stage == 'check':
            self._checking_updates = False
        self._sync_tray_update()
        if self.controller.quitting:
            return
        if stage == 'check':
            if self._manual_check:
                self._manual_check = False
                QMessageBox.information(self, '检查更新',
                                        '暂时无法检查更新，请稍后重试。')
            return
        decision = payload.get('decision') or self._download_decision or {}
        if decision.get('kind') == KIND_FORCED or \
                self.controller.state == 'update_required':
            QMessageBox.warning(self, '更新失败',
                                '自动更新未能完成，请手动下载并安装新版本。')
            self._show_forced_dialog(can_download=False)
        else:
            message = ('更新暂时无法安装，请稍后重试。' if stage == 'prepare'
                       else '更新下载未完成，请稍后重试。')
            QMessageBox.warning(self, '更新失败',
                                message)

    def _close_recommended_dialog(self):
        if self._recommended_dialog is not None:
            dialog = self._recommended_dialog
            self._recommended_dialog = None
            dialog.reject()

    def _close_force_dialog(self):
        if self._force_dialog is not None:
            dialog = self._force_dialog
            self._force_dialog = None
            dialog.allow_close()
            dialog.reject()

    def _close_download_dialog(self):
        if self._download_dialog is not None:
            dialog = self._download_dialog
            self._download_dialog = None
            dialog.allow_close()
            dialog.reject()

    def _apply_update(self):
        if self._apply_pending or self.controller.quitting:
            return
        self._apply_pending = True
        if self._request_quit(confirm=True):
            self._close_and_quit()
        elif not self._quit_pending:
            self._apply_pending = False

    def _request_quit(self, *, confirm=False):
        """True when the app may quit now; False when deferred or cancelled."""
        if self._quit_pending:
            return False
        if confirm and self.controller.capturing:
            answer = QMessageBox.question(
                self, '重启会参谋', '正在连接会议，停止连接并重启以完成更新？',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return False
        self.controller.quitting = True
        self._login_timer.stop()
        self._session_timer.stop()
        self._presence_timer.stop()
        self._update_timer.stop()
        if not self.controller.capturing:
            return True
        LOG.info('quit requested while capturing; stopping capture')
        self._begin_clean_quit()
        return False

    def _begin_clean_quit(self):
        """Stop capture cleanly, then let ``_poll_quit`` finish the quit."""
        if self._quit_pending:
            return
        self._quit_pending = True
        self._quit_ticks = 0
        self.controller.do_stop_capture()
        self.tray.set_state(color=IDLE_COLOR, label='正在退出…',
                            capturing=True)
        self._quit_timer.start()

    def _poll_quit(self):
        self._quit_ticks += 1
        if not self.controller.capturing or self._quit_ticks >= 60:
            self._quit_timer.stop()
            self._close_and_quit()

    def _close_and_quit(self):
        if self._apply_pending:
            try:
                outcome = self.updater.commit()
            except Exception:  # noqa: BLE001 - manual fallback keeps app alive
                self._apply_pending = False
                self._resume_after_update()
                LOG.exception('update commit failed')
                QMessageBox.critical(
                    self, '更新失败',
                    '更新未能完成，请手动下载并安装新版本。')
                return
            self._apply_pending = False
            if outcome == 'deferred':
                self._resume_after_update()
                QMessageBox.information(
                    self, '更新已就绪',
                    '更新已就绪，重新打开会参谋后生效。')
                return
        self._prepare_exit()
        LOG.info('quitting')
        if self._app is not None:
            self._app.quit()

    def _prepare_exit(self):
        self._quitting = True
        self._presence_timer.stop()
        self.controller.close_diagnostics()
        self.controller.stop_presence()
        self.popup_manager.hide_all()
        if self.permissions_dialog is not None:
            self.permissions_dialog.close()
        self._close_recommended_dialog()
        self._close_force_dialog()
        self._close_download_dialog()
        self._close_binding_conflict()
        self.settings_dialog.close()

    def _resume_after_update(self):
        self._quit_pending = False
        self.controller.quitting = False
        self._on_page_changed(self.controller.state)
        if self._frozen:
            self._update_timer.start()

    def _save_server(self, auto_connect, auto_start, notifications_enabled=True):
        try:
            autostart.set_enabled(auto_start)
        except OSError as exc:
            self.settings_page.show_error(f'无法设置开机自动启动：{exc}')
            return
        config_mod.save_auto_start(self.controller.store, auto_start)
        config_mod.save_auto_connect(self.controller.store, auto_connect)
        self.controller.do_set_notifications_paused(not notifications_enabled)
        self.dashboard_page.set_auto_connect(auto_connect)
        if auto_connect:
            self.controller._auto_attempted_session_id = None
        try:
            self.controller.do_save_server(self.controller.server_url)
        except ValueError as exc:
            self.settings_page.show_error(str(exc))

    def _on_page_changed(self, state):
        if self.controller.quitting:
            return
        if state == 'settings':
            # Settings is an independent window over the current page; keep the
            # underlying timers running so closing it resumes seamlessly.
            self._open_settings()
            return
        self.settings_dialog.hide()
        if state != 'login':
            self._close_binding_conflict()
        if state == 'login':
            self.dashboard_page.update_sessions({})
            self.stack.setCurrentWidget(self.login_page)
        else:
            self.stack.setCurrentWidget(self.dashboard_page)
        if state == 'login':
            self._login_timer.start()
            self._presence_timer.stop()
            if self.controller.job is not None:
                self._stats_timer.start()
            self.tray.set_state(color=IDLE_COLOR, label='未登录',
                                capturing=self.controller.capturing)
        else:
            self._login_timer.stop()
        if state == 'listing':
            if not self.controller.capturing:
                self.dashboard_page.stop_run()
            self._presence_timer.start()
            self._session_timer.setInterval(SESSION_POLL_INTERVAL_MS)
            self._session_timer.start()
            self._poll_sessions()
        elif state == 'capturing':
            self._presence_timer.start()
            self._session_timer.setInterval(SESSION_POLL_CAPTURING_MS)
            self._session_timer.start()
            self._stats_timer.start()
        elif state == 'update_required':
            self._session_timer.stop()
            self._login_timer.stop()
            self._presence_timer.stop()
            if self.controller.job is None:
                self._stats_timer.stop()
            self._sync_tray_update()
        else:
            self._session_timer.stop()
            if self.controller.job is None:
                self._stats_timer.stop()

    def _open_settings(self):
        self.settings_page.auto_checkbox.setChecked(
            config_mod.load_state(self.controller.store)['auto_connect'])
        self.settings_page.auto_start_checkbox.setChecked(
            config_mod.auto_start_enabled(self.controller.store))
        self.settings_page.notifications_checkbox.setChecked(
            not config_mod.notification_paused(self.controller.store))
        self._on_diagnostics_changed(
            self.controller.diagnostics.enabled,
            self.controller.diagnostics.has_exportable())
        self.settings_page.logout_button.setEnabled(
            self.controller.token is not None and not self.controller.capturing)
        self.settings_page.show_error('')
        self.settings_dialog.show()
        self._activate_foreground()
        self.settings_dialog.raise_()
        self.settings_dialog.activateWindow()

    def _tick_login(self):
        self.controller.run_async(self.controller.do_login_tick)

    def _poll_sessions(self):
        self.controller.run_async(self.controller.do_poll_sessions)
        self.controller.run_async(self.controller.do_poll_notifications)

    def _start_capture(self, session):
        if self.controller.state == 'update_required':
            self.dashboard_page.set_error('请先完成客户端更新')
            return
        args = session.get('recorder_command_args')
        if not args:
            self.dashboard_page.set_error('当前会话无法连接')
            return
        self.controller.run_async(
            lambda: self.controller.do_poll_sessions(connect_id=session['session_id']))

    def _on_capture_finished(self, result):
        if self.controller.quitting:
            return
        if self.controller.job is None and self.controller.state == 'login':
            self._stats_timer.stop()
        self.dashboard_page.stop_run()
        code = result.get('exit_code') if isinstance(result, dict) else None
        notes = {0: '', 2: '会话已失效，请回飞书重新上线',
                 3: '连接失败，请稍后重试', 130: '连接已中断'}
        note = notes.get(code if isinstance(code, int) else -1, '连接已断开')
        result_error = isinstance(result, dict) and bool(result.get('error'))
        permission_blocked = isinstance(result, dict) and bool(result.get('permission_blocked'))
        if result_error:
            note = result['error']
            if self.controller.permissions is not None:
                if screen_permission_error(note):
                    self.controller._screen_permission_rejected = True
                if not self.controller.check_permissions():
                    note = '缺少系统权限，请完成授权后重新打开客户端'
        if permission_blocked:
            note = '系统权限已关闭，请完成授权'
        if note and self.dashboard_page.session is None and not (result_error or permission_blocked):
            note = ''
        self.dashboard_page.set_error(note, session_scoped=True)
        if self.controller.state == 'update_required':
            self._maybe_show_forced_dialog()
            return
        self._poll_sessions()
        if self._pending_recommended is not None:
            decision = self._pending_recommended
            self._pending_recommended = None
            self._show_recommended(decision)


def run(argv=None):
    import sys
    from .logging_setup import setup_logging
    setup_logging()
    LOG.info('gui starting')
    app = QApplication(sys.argv if argv is None else argv)
    if platforms.configure_accessory_application():
        LOG.info('running as macOS menu-bar app without Dock icon')
    app.setWindowIcon(brand_icon())
    controller = Controller(config_mod.default_store(),
                            permissions=default_permissions(),
                            notifications_root=platforms.notification_root())
    try:
        autostart.set_enabled(config_mod.auto_start_enabled(controller.store))
    except OSError:
        LOG.exception('failed to synchronize login startup registration')
    window = MainWindow(controller)
    window.show()
    window._activate_foreground()
    controller.do_boot()
    code = app.exec()
    LOG.info('gui exited code=%s', code)
    return code


def main(argv=None):
    return run(argv)
