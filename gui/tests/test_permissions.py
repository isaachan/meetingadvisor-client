"""Permission gating must survive upgrades, revocation and misleading preflight results."""
import os
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from gui import config
from gui.permissions import KINDS, MacPermissions, all_granted, default_permissions

try:
    from PySide6.QtWidgets import QApplication
    from gui.app import Controller, MainWindow
    UI_READY = True
except ImportError:
    UI_READY = False

GRANTED = dict.fromkeys(KINDS, 'granted')
SESSION = {'session_id': 's-1', 'phase': 'running', 'recorder_command_args': {
    'session': 's-1', 'event': 'e', 'url': 'ws://test', 'token': 't', 'mic': True}}


class NativePermissionTests(unittest.TestCase):
    def test_query_maps_states_without_requesting_any_permission(self):
        api = Mock()
        api.meetingadvisor_permission_status.side_effect = [3, 0, 2]
        permissions = MacPermissions(loader=lambda: api)
        self.assertEqual(permissions.snapshot(), {
            'screen': 'granted', 'microphone': 'not_determined', 'accessibility': 'denied'})
        api.meetingadvisor_permission_request.assert_not_called()

    def test_missing_library_unknown_status_and_partial_snapshot_fail_closed(self):
        with self.assertLogs('gui.permissions', level='ERROR'):
            snapshot = MacPermissions(loader=Mock(side_effect=OSError('missing'))).snapshot()
        self.assertEqual(snapshot, dict.fromkeys(KINDS, 'unavailable'))
        api = Mock()
        api.meetingadvisor_permission_status.return_value = 99
        self.assertFalse(all_granted(MacPermissions(loader=lambda: api).snapshot()))
        self.assertFalse(all_granted({'screen': 'granted'}))
        self.assertFalse(all_granted({}))

    def test_explicit_request_only_requests_missing_kind(self):
        api = Mock()
        api.meetingadvisor_permission_status.side_effect = lambda kind: 0 if kind == 1 else 3
        permissions = MacPermissions(loader=lambda: api)
        permissions.request('screen')
        api.meetingadvisor_permission_request.assert_not_called()
        permissions.request('microphone')
        api.meetingadvisor_permission_request.assert_called_once_with(1)

    def test_non_macos_has_no_native_permission_service(self):
        for platform in ('win32', 'linux'):
            with patch('gui.permissions.sys.platform', platform):
                self.assertIsNone(default_permissions())
        with patch('gui.permissions.sys.platform', 'darwin'):
            self.assertIsInstance(default_permissions(), MacPermissions)


@unittest.skipUnless(UI_READY, 'PySide6 not installed')
class PermissionsFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.snapshot = dict(GRANTED)
        self.permissions = Mock()
        self.permissions.snapshot.side_effect = lambda: dict(self.snapshot)
        self.store = config.MemoryConfigStore()
        config.save_device_token(self.store, 'existing-token')
        self.client = Mock()
        self.client.sessions.return_value = {'user': {'open_id': 'ou-test'}, 'sessions': [SESSION]}
        self.job = Mock(finished=False)
        self.factory = Mock(return_value=self.job)
        self.controller = Controller(self.store, permissions=self.permissions,
                                     client_factory=lambda: self.client,
                                     job_factory=self.factory,
                                     local_presence=lambda: True)
        self.window = MainWindow(self.controller)
        self.controller.run_async = Mock()
        self.dialog = self.window.permissions_dialog

    def tearDown(self):
        self.window._prepare_exit()
        for timer in (self.window._login_timer, self.window._session_timer,
                      self.window._stats_timer, self.window._presence_timer,
                      self.window._quit_timer,
                      self.window._update_timer, self.window.tray._retry_timer):
            timer.stop()
        self.app.removeEventFilter(self.window)
        self.window.tray.tray.hide()
        self.window.close()

    def test_manual_upgrade_boot_keeps_login_and_shows_each_missing_permission(self):
        for key in KINDS:
            with self.subTest(key=key):
                self.snapshot = dict(GRANTED, **{key: 'denied'})
                self.controller.do_boot()
                self.assertEqual(self.controller.token, 'existing-token')
                self.assertTrue(self.dialog.isVisible())
                self.assertIn('未授权', self.dialog.labels[key].text())
                self.assertFalse(self.dialog.done_button.isEnabled())
                self.dialog.close()
        self.permissions.request.assert_not_called()
        self.factory.assert_not_called()

    def test_granted_boot_does_not_show_or_request(self):
        self.controller.do_boot()
        self.assertFalse(self.dialog.isVisible())
        self.permissions.request.assert_not_called()

    def test_start_blocks_missing_or_unknown_permissions_before_job_creation(self):
        self.controller.do_boot()
        for key in KINDS:
            for status in ('denied', 'not_determined', 'restricted', 'unavailable'):
                with self.subTest(key=key, status=status):
                    self.snapshot = dict(GRANTED, **{key: status})
                    self.assertIsNone(self.controller.do_start_capture(SESSION))
                    self.assertTrue(self.dialog.isVisible())
                    self.assertIsNone(self.controller.job)
        self.factory.assert_not_called()

    def test_auto_connect_blocked_then_restored_after_grant_and_completion(self):
        self.snapshot['microphone'] = 'not_determined'
        self.controller.do_boot()
        self.controller.do_poll_sessions()
        self.factory.assert_not_called()
        self.assertEqual(self.controller._auto_attempted_session_id, 's-1')
        self.controller.run_async.reset_mock()
        self.dialog.finish()
        self.controller.run_async.assert_not_called()
        self.snapshot = dict(GRANTED)
        self.dialog.finish()
        self.assertFalse(self.dialog.isVisible())
        self.assertFalse(self.dialog.timer.isActive())
        self.controller.run_async.assert_called_once_with(self.controller.do_permissions_ready)
        self.controller.do_permissions_ready()
        self.factory.assert_called_once()
        self.job.start.assert_called_once()

    def test_completing_permissions_preserves_manual_connection_preference(self):
        config.save_auto_connect(self.store, False)
        self.controller.do_boot()
        self.controller.do_permissions_ready()
        self.factory.assert_not_called()
        self.controller.do_start_capture(SESSION)
        self.factory.assert_called_once()

    def test_actual_sck_denial_overrides_granted_preflight_and_shows_while_hidden(self):
        self.controller.do_boot()
        self.window.hide()
        error = 'Error Domain=com.apple.ScreenCaptureKit.SCStreamErrorDomain Code=-3801 TCC'
        self.window._on_capture_finished({'exit_code': 3, 'error': error})
        self.assertTrue(self.dialog.isVisible())
        self.assertIn('系统刚刚拒绝', self.dialog.message.text())
        self.assertIn('未授权', self.dialog.labels['screen'].text())
        self.assertNotIn('SCStreamErrorDomain', self.window.dashboard_page.error)
        # Timer/manual refresh cannot silently clear a real denial using stale preflight.
        self.dialog.refresh()
        self.assertFalse(self.dialog.done_button.isEnabled())
        self.assertIsNone(self.controller.do_start_capture(SESSION))
        self.factory.assert_not_called()

    def test_other_capture_error_is_not_misreported_as_permission_denial(self):
        self.controller.do_boot()
        self.window._on_capture_finished({'exit_code': 3, 'error': 'network failure'})
        self.assertFalse(self.dialog.isVisible())
        self.assertFalse(self.controller._screen_permission_rejected)

    def test_revoking_permission_during_recording_stops_and_prompts_once(self):
        self.controller.do_boot()
        self.controller.do_start_capture(SESSION)
        self.job.stats.return_value = {'session_id': 's-1', 'sources': {}}
        self.snapshot['microphone'] = 'denied'
        self.controller._last_permission_check = 0
        self.window.hide()
        self.controller.poll_capture_stats()
        self.assertTrue(self.dialog.isVisible())
        self.job.request_stop.assert_called_once_with()
        self.controller.poll_capture_stats()
        self.job.request_stop.assert_called_once_with()
        self.job.finished = True
        self.job.result = {'exit_code': 0}
        self.controller.poll_capture_stats()
        self.assertIn('系统权限已关闭', self.window.dashboard_page.error)
        self.assertIsNone(self.controller.job)

    def test_guidance_reuses_dialog_requests_on_click_and_opens_exact_settings(self):
        self.snapshot['microphone'] = 'not_determined'
        self.controller.do_boot()
        first = self.dialog
        self.controller.check_permissions()
        self.assertIs(self.window.permissions_dialog, first)
        self.dialog.requests['microphone'].click()
        self.permissions.request.assert_called_once_with('microphone')
        with patch('gui.ui.permissions.QDesktopServices.openUrl') as open_url:
            for key, pane in [('screen', 'ScreenCapture'), ('microphone', 'Microphone'),
                              ('accessibility', 'Accessibility')]:
                self.dialog.open_settings(key)
                self.assertTrue(open_url.call_args.args[0].toString().endswith(f'Privacy_{pane}'))

    def test_closing_dialog_keeps_recording_blocked_and_settings_can_reopen_it(self):
        self.snapshot['screen'] = 'denied'
        self.controller.do_boot()
        self.dialog.close()
        self.assertFalse(self.dialog.timer.isActive())
        self.assertIsNone(self.controller.do_start_capture(SESSION))
        self.dialog.close()
        self.assertTrue(self.window.settings_page.permissions_button.isVisibleTo(
            self.window.settings_page))
        self.window.settings_page.permissions_button.click()
        self.assertTrue(self.dialog.isVisible())
        menu_texts = [action.text()
                      for action in self.window.tray.menu.actions()
                      if not action.isSeparator()]
        self.assertNotIn('系统权限…', menu_texts)

    def test_quitting_and_upgrade_required_still_block_recording_after_grant(self):
        self.controller.do_boot()
        self.controller.state = 'update_required'
        self.assertIsNone(self.controller.do_start_capture(SESSION))
        self.controller.quitting = True
        self.controller.do_permissions_ready()
        self.factory.assert_not_called()
