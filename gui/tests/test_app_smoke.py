"""Offscreen UI and controller tests for the single-session monitor."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

try:
    import PySide6  # noqa: F401
    from PySide6.QtCore import QEvent, QObject, Qt, Signal
    from PySide6.QtWidgets import (QApplication, QLabel, QMessageBox,
                                   QPushButton, QWidget)
    PYSIDE_READY = True
except ImportError:
    PYSIDE_READY = False

from gui import __version__ as GUI_VERSION
from gui import config as config_mod
from gui.api import ApiError, NetworkError
from gui.diagnostics import DiagnosticsManager

if PYSIDE_READY:
    from gui.app import WINDOW_HEIGHT, WINDOW_WIDTH, Controller, MainWindow
    from gui.ui.pages import DashboardPage, LoginPage, StatusOrb


@unittest.skipUnless(PYSIDE_READY, 'PySide6 not installed')
class AppSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.store = config_mod.MemoryConfigStore()
        # Most cases exercise manual capture; fresh-install defaults are tested below.
        config_mod.save_auto_connect(self.store, False)
        self.client = ScriptedClient()
        self.diagnostics = DiagnosticsManager(
            self.store, root=Path(self._temp.name) / 'diagnostics',
            capture_root=Path(self._temp.name) / 'audio',
            log_dir=Path(self._temp.name) / 'logs',
            environment_collector=lambda: {'test': True})
        self.addCleanup(self.diagnostics.stop)
        self.controller = Controller(
            self.store, client_factory=lambda: self.client,
            job_factory=lambda args, out_root: FakeJob(args),
            capture_out_root=self._temp.name, diagnostics=self.diagnostics,
            local_presence=lambda: True)
        self.window = MainWindow(self.controller)
        # Tests drive synchronous core methods; no background HTTP workers.
        self.controller.run_async = lambda work: None
        self.addCleanup(self.close_window)

    def close_window(self):
        self.window._prepare_exit()
        self.diagnostics.stop()
        for timer in (self.window._login_timer, self.window._session_timer,
                      self.window._stats_timer, self.window._presence_timer,
                      self.window._quit_timer,
                      self.window._update_timer, self.window.tray._retry_timer):
            timer.stop()
        self.app.removeEventFilter(self.window)
        self.window.tray.tray.hide()
        self.window.close()

    def login_with_stored_token(self):
        config_mod.save_device_token(self.store, 'dt-x')
        self.controller.do_boot()

    def test_first_login_and_settings(self):
        self.store.delete(config_mod.KEY_AUTO_CONNECT)
        self.controller.do_boot()
        self.assertEqual(self.controller.state, 'login')
        self.assertIsInstance(self.window.stack.currentWidget(), LoginPage)
        self.assertIn('https://accounts.feishu.cn/', self.window.login_page.link_label.text())
        self.window.tray.settings_action.trigger()
        self.assertTrue(self.window.settings_dialog.isVisible())
        self.assertIsInstance(self.window.stack.currentWidget(), LoginPage)
        self.assertTrue(self.window.settings_page.auto_checkbox.isChecked())
        self.assertEqual(self.controller.server_url, config_mod.DEFAULT_SERVER_URL)

    def test_boot_survives_login_network_error(self):
        self.client.start_error = NetworkError('<urlopen error [Errno 22]>')
        self.controller.do_boot()  # 服务器不可达时不得在 boot 期抛出
        self.assertEqual(self.controller.state, 'login')
        self.assertIsInstance(self.window.stack.currentWidget(), LoginPage)
        self.assertIn('重试', self.window.login_page.status_label.text())
        self.assertNotIn('https://accounts.feishu.cn/', self.window.login_page.link_label.text())
        self.client.start_error = None
        self.controller.do_start_login()  # 「刷新登录链接」恢复
        self.assertIn('https://accounts.feishu.cn/', self.window.login_page.link_label.text())

    def test_auto_start_defaults_saves_reopens_and_restores(self):
        self.login_with_stored_token()
        self.window._open_settings()
        page = self.window.settings_page
        self.assertEqual(page.auto_start_checkbox.text(), '开机自动启动')
        self.assertTrue(page.auto_start_checkbox.isChecked())
        with patch('gui.app.autostart.set_enabled') as register:
            page.auto_start_checkbox.setChecked(False)
            page._emit_saved()
            register.assert_called_once_with(False)
            self.assertFalse(config_mod.auto_start_enabled(self.store))
            self.window._open_settings()
            self.assertFalse(page.auto_start_checkbox.isChecked())
            page.restore_button.click()
            self.assertTrue(page.auto_start_checkbox.isChecked())
            self.assertFalse(config_mod.auto_start_enabled(self.store))
            page._emit_saved()
            register.assert_called_with(True)
            self.assertTrue(config_mod.auto_start_enabled(self.store))

    def test_notification_pause_popup_wiring(self):
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        self.window._open_settings()
        page = self.window.settings_page
        self.assertFalse(page.pause_notifications_checkbox.isChecked())
        page.pause_notifications_checkbox.setChecked(True)
        with patch('gui.app.autostart.set_enabled'):
            page._emit_saved()
        self.assertTrue(config_mod.notification_paused(self.store))
        self.assertTrue(page.pause_notifications_checkbox.isChecked())

        paused_event = {
            'id': 'n1', 'kind': 'reply', 'category': 'reply', 'title': '周会',
            'meeting_no': '111', 'session_id': 's-1', 'text': '暂停时不弹窗',
            'created_at': 100.0, 'popup': True, 'cursor': 'n1'}
        self.client.notifications_payload = {
            'notifications': [paused_event], 'next_cursor': 'c1'}
        self.controller.do_poll_notifications()
        self.assertEqual(self.window.popup_manager.reply_cards, [])
        self.assertTrue(self.controller.notification_store.is_seen('n1'))
        menu_texts = [action.text()
                      for action in self.window.tray.menu.actions()]
        self.assertNotIn('最近通知', menu_texts)

        page.pause_notifications_checkbox.setChecked(False)
        with patch('gui.app.autostart.set_enabled'):
            page._emit_saved()
        self.assertFalse(config_mod.notification_paused(self.store))
        self.assertEqual(config_mod.notification_cursor(self.store), 'c1')

        reply = dict(paused_event, id='n2', text='新回复', cursor='n2')
        self.client.notifications_payload = {
            'notifications': [reply], 'next_cursor': 'c2'}
        self.controller.do_poll_notifications()
        self.assertEqual(
            [card.notification['id']
             for card in self.window.popup_manager.reply_cards], ['n2'])

    def test_auto_start_registration_failure_keeps_preference_and_settings(self):
        self.login_with_stored_token()
        self.window._open_settings()
        page = self.window.settings_page
        page.auto_start_checkbox.setChecked(False)
        with patch('gui.app.autostart.set_enabled', side_effect=OSError('denied')):
            page._emit_saved()
        self.assertIn('无法设置开机自动启动', page.error_label.text())
        self.assertTrue(config_mod.auto_start_enabled(self.store))
        self.assertTrue(self.window.settings_dialog.isVisible())

    def test_login_completion_and_token_expiry(self):
        self.controller.do_boot()
        self.client.poll_result = {'status': 'completed', 'device_token': 'dt-2',
                                   'user': {'open_id': 'ou_A'}}
        self.controller.do_login_tick()
        self.assertEqual(self.controller.state, 'listing')
        self.assertIsInstance(self.window.stack.currentWidget(), DashboardPage)
        self.client.sessions_error = ApiError(401, 'bad_token', 'x')
        self.assertIsNone(self.controller.do_poll_sessions())
        self.assertEqual(self.controller.state, 'login')
        self.assertIsNone(config_mod.load_state(self.store)['device_token'])

    @unittest.skipIf(os.name == 'nt', 'macOS file store requires POSIX permissions')
    def test_file_store_login_survives_restart_and_revocation_clears_disk(self):
        root = Path(self._temp.name) / 'config'
        self.controller.store = config_mod.FileConfigStore(root)
        self.controller.do_boot()
        self.assertEqual(self.controller.state, 'login')
        self.client.poll_result = {'status': 'completed', 'device_token': 'dt-file',
                                   'user': {'open_id': 'ou_A'}}
        self.controller.do_login_tick()
        restarted = Controller(config_mod.FileConfigStore(root),
                               client_factory=lambda: self.client,
                               local_presence=lambda: True)
        restarted.do_boot()
        self.assertEqual(restarted.state, 'listing')
        self.assertEqual(restarted.token, 'dt-file')
        self.client.sessions_error = ApiError(401, 'bad_token', 'x')
        restarted.do_poll_sessions()
        self.assertEqual(restarted.state, 'login')
        self.assertIsNone(config_mod.FileConfigStore(root).get(config_mod.KEY_DEVICE_TOKEN))

    def test_login_binding_conflict_dialog_fallback_name_and_replace_failure(self):
        from gui.login import default_device_name
        self.controller.do_boot()
        self.assertEqual(self.client.device_name, default_device_name())
        self.client.poll_result = {'status': 'binding_conflict',
                                   'bound_device': {'name': None, 'bound_at': 1}}
        self.controller.do_login_tick()
        self.assertEqual(self.controller.state, 'login')
        dialog = self.window.binding_dialog
        self.assertIsNotNone(dialog)
        self.assertEqual(dialog.bound_device_name, '另一台电脑')
        self.assertIn('另一台电脑', dialog.message_label.text())
        self.client.replace_result = NetworkError('down')
        self.controller.do_replace_device()
        self.assertEqual(dialog.status_label.text(), '移除旧电脑失败，请重试')
        self.assertTrue(dialog.confirm_button.isEnabled())
        self.assertEqual(self.controller.state, 'login')
        self.client.replace_result = {'status': 'completed', 'device_token': 'dt-new',
                                      'user': {'open_id': 'ou_A'}}
        self.controller.do_replace_device()
        self.assertEqual(self.controller.state, 'listing')
        self.assertEqual(config_mod.load_state(self.store)['device_token'], 'dt-new')
        self.assertIsNone(self.window.binding_dialog)

    def test_login_binding_conflict_cancel_stops_polling_and_keeps_binding(self):
        self.controller.do_boot()
        self.client.poll_result = {'status': 'binding_conflict',
                                   'bound_device': {'name': 'Old-Mac'}}
        self.controller.do_login_tick()
        self.assertEqual(self.window.binding_dialog.bound_device_name, 'Old-Mac')
        self.window._cancel_binding_conflict()
        self.assertIsNone(self.window.binding_dialog)
        self.assertFalse(self.controller.flow.in_progress)
        self.assertIsNone(config_mod.load_state(self.store)['device_token'])
        self.assertEqual(self.controller.state, 'login')
        self.client.poll_result = {'status': 'completed', 'device_token': 'dt-x'}
        self.controller.do_login_tick()
        self.assertEqual(self.controller.state, 'login')

    def test_login_start_upgrade_required_enters_update_state(self):
        self.client.start_error = ApiError(426, 'upgrade_required', 'x',
                                           min_supported='0.1.6')
        events = []
        self.controller.update_required.connect(events.append)
        self.controller.do_boot()
        self.assertEqual(self.controller.state, 'update_required')
        self.assertEqual(self.controller.update_info['min_supported'], '0.1.6')
        self.assertEqual(events, [{'min_supported': '0.1.6'}])

    def test_login_poll_upgrade_required_enters_update_state(self):
        self.controller.do_boot()
        self.client.poll_result = ApiError(426, 'upgrade_required', 'x',
                                           min_supported='0.1.6')
        self.controller.do_login_tick()
        self.assertEqual(self.controller.state, 'update_required')
        self.assertFalse(self.controller.flow.in_progress)

    def test_sessions_upgrade_required_keeps_token(self):
        self.login_with_stored_token()
        self.client.sessions_error = ApiError(426, 'upgrade_required', 'x',
                                              min_supported='0.1.6')
        self.assertIsNone(self.controller.do_poll_sessions())
        self.assertEqual(self.controller.state, 'update_required')
        self.assertEqual(self.controller.token, 'dt-x')
        self.assertFalse(self.controller.offline)

    def test_capture_finish_keeps_update_state_and_rejects_new_capture(self):
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        session = self.client.sessions_payload['sessions'][0]
        self.controller.do_start_capture(session)
        self.assertEqual(self.controller.state, 'capturing')
        self.controller.enter_update_required({'min_supported': '0.1.6'})
        self.assertEqual(self.controller.state, 'update_required')
        self.controller.job.finish()
        self.controller.poll_capture_stats()
        self.assertIsNone(self.controller.job)
        self.assertEqual(self.controller.state, 'update_required')
        self.assertIsNone(self.controller.do_start_capture(session))

    def test_diagnostics_toggle_marker_and_export(self):
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        self.window._open_settings()
        page = self.window.settings_page
        self.assertFalse(page.diagnostics_checkbox.isChecked())
        self.assertFalse(page.heard_button.isEnabled())
        self.assertFalse(page.export_button.isEnabled())
        page.diagnostics_checkbox.setChecked(True)
        self.assertTrue(self.controller.diagnostics.enabled)
        self.assertTrue(config_mod.diagnostics_enabled(self.store))
        self.assertTrue(page.diagnostics_checkbox.isChecked())
        self.assertTrue(page.heard_button.isEnabled())
        self.assertTrue(page.export_button.isEnabled())

        session = self.client.sessions_payload['sessions'][0]
        self.controller.do_start_capture(session)
        self.assertTrue(self.controller.capturing)
        self.controller.poll_capture_stats()
        self.assertTrue(page.export_button.isEnabled())
        page.heard_button.click()
        self.controller.job.finish()
        self.controller.poll_capture_stats()

        directory = next((Path(self._temp.name) / 'diagnostics').glob('diag-*'))
        events = [json.loads(line) for line in
                  (directory / 'diagnostics.jsonl').read_text().splitlines()]
        self.assertIn('heard_remote_audio', [row['event'] for row in events])
        self.assertIn('started', [row['event'] for row in events if row['category'] == 'capture'])
        self.assertIn('finished', [row['event'] for row in events if row['category'] == 'capture'])

        destination = Path(self._temp.name) / 'export.zip'
        with patch('gui.app.QFileDialog.getSaveFileName',
                   return_value=(str(destination), 'ZIP (*.zip)')), \
                patch('gui.app.QMessageBox.information') as info:
            self.window._export_diagnostics()
        self.assertTrue(destination.is_file())
        info.assert_called_once()
        with __import__('zipfile').ZipFile(destination) as archive:
            self.assertIn('manifest.json', archive.namelist())
            self.assertFalse(any(name.endswith('.wav') for name in archive.namelist()))

        page.diagnostics_checkbox.setChecked(False)
        self.assertFalse(self.controller.diagnostics.enabled)
        self.assertFalse(config_mod.diagnostics_enabled(self.store))
        self.assertFalse(page.heard_button.isEnabled())
        self.assertFalse(page.export_button.isEnabled())

    def test_settings_has_no_about_button(self):
        self.login_with_stored_token()
        self.window._open_settings()
        page = self.window.settings_page
        self.assertFalse(hasattr(page, 'about_button'))
        texts = [label.text() for label in page.findChildren(QLabel)]
        self.assertNotIn('关于', texts)

    def test_enabling_diagnostics_during_capture_records_current_session(self):
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        session = self.client.sessions_payload['sessions'][0]
        session_id = session['recorder_command_args']['session']
        self.controller.do_start_capture(session)
        self.assertFalse(self.controller.diagnostics.enabled)

        self.assertTrue(self.controller.do_set_diagnostics(True))
        self.controller.poll_capture_stats()
        self.controller.job.finish()
        self.controller.poll_capture_stats()

        directory = next((Path(self._temp.name) / 'diagnostics').glob('diag-*'))
        events = [json.loads(line) for line in
                  (directory / 'diagnostics.jsonl').read_text().splitlines()]
        capture_events = [row for row in events if row['category'] == 'capture']
        started = [row for row in capture_events if row['event'] == 'started']
        self.assertEqual([row['session_id'] for row in started], [session_id])
        self.assertIn('stats', [row['event'] for row in capture_events])
        self.assertIn('finished', [row['event'] for row in capture_events])

    def _stub_updater(self):
        stub = StubUpdater()
        self.window.updater = stub
        return stub

    def test_manual_check_with_no_update_reports_latest(self):
        stub = self._stub_updater()
        action = self.window.tray.check_update_action
        self.assertEqual(action.text(), f'检查更新（v{GUI_VERSION}）')
        with patch.object(QMessageBox, 'information') as info:
            self.window._check_updates(manual=True)
            self.assertEqual(action.text(), '正在检查更新…')
            stub.state = 'idle'
            self.window._on_updater_state('idle')
        self.assertEqual(stub.check_calls, 1)
        info.assert_called_once()
        self.assertEqual(action.text(), f'检查更新（v{GUI_VERSION}）')

    def test_update_failure_menu_distinguishes_stages_and_check_retries_check(self):
        stub = self._stub_updater()
        detail = '<urlopen error timed out>'
        messages = {'check': '暂时无法检查更新，请稍后重试。',
                    'download': '更新下载未完成，请稍后重试。',
                    'prepare': '更新暂时无法安装，请稍后重试。'}
        for stage, label in (('check', '检查更新失败'), ('download', '下载更新失败'),
                             ('prepare', '更新安装准备失败')):
            with self.subTest(stage=stage), \
                    patch.object(QMessageBox, 'warning') as warning, \
                    patch.object(QMessageBox, 'information') as info, \
                    self.assertLogs('gui.app', level='ERROR') as logs:
                stub.state = 'failed'
                self.window._manual_check = True
                self.window._on_update_failed({'stage': stage, 'error': detail})
                self.assertEqual(self.window.tray.check_update_action.text(),
                                 f'{label}，点击重试')
                self.assertIn(f'stage={stage}', '\n'.join(logs.output))
                self.assertIn(detail, '\n'.join(logs.output))
                dialog = info if stage == 'check' else warning
                self.assertEqual(dialog.call_args.args[2], messages[stage])
        with patch.object(QMessageBox, 'warning') as warning, \
                patch.object(self.window, '_show_forced_dialog'), \
                self.assertLogs('gui.app', level='ERROR') as logs:
            self.window._on_update_failed({'stage': 'prepare', 'error': detail,
                                          'decision': {'kind': 'forced'}})
        self.assertEqual(warning.call_args.args[2],
                         '自动更新未能完成，请手动下载并安装新版本。')
        self.assertIn(detail, '\n'.join(logs.output))
        # A previous available version must not turn a failed check retry into download.
        self.window._available_decision = {'version': '0.1.6'}
        self.window._update_failure_stage = 'check'
        with patch.object(self.window, '_check_updates') as check, \
                patch.object(self.window, '_show_recommended') as recommend:
            self.window._on_update_action()
        check.assert_called_once_with(manual=True)
        recommend.assert_not_called()

    def test_update_check_preserves_connection_state_and_existing_errors(self):
        page = self.window.dashboard_page
        session = self.client.sessions_payload['sessions'][0]
        for status in ('waiting', 'connected', 'error'):
            for outcome in ('idle', 'failed', 'available'):
                for manual in (False, True):
                    with self.subTest(status=status, outcome=outcome, manual=manual):
                        page.stop_run()
                        page.update_sessions({'sessions': []})
                        page.set_error('')
                        if status == 'connected':
                            page.start_run(session)
                            job = FakeJob(session['recorder_command_args'])
                            job.start()
                            page.update_stats(job.stats())
                        elif status == 'error':
                            page.set_error('连接失败，请稍后重试')
                        self.assertEqual(page.orb.color, {
                            'waiting': '#b7c0ca', 'connected': '#38a976',
                            'error': '#d8645e'}[status])
                        stub = self._stub_updater()

                        def connection_state():
                            return (page.orb.color, page.orb.toolTip(), page.error,
                                    page.capturing, page.connected,
                                    self.window.tray.tray.toolTip())

                        before = connection_state()
                        with patch.object(QMessageBox, 'information') as info, \
                                patch.object(self.window, '_show_recommended') as recommend:
                            self.window._check_updates(manual=manual)
                            self.assertEqual(connection_state(), before)
                            action = self.window.tray.check_update_action
                            self.assertEqual(action.text(), '正在检查更新…')
                            self.assertFalse(action.isEnabled())
                            stub.state = outcome
                            self.window._on_updater_state(outcome)
                            if outcome == 'failed':
                                self.window._on_update_failed({'stage': 'check', 'error': 'test'})
                            elif outcome == 'available':
                                self.window._on_update_available({
                                    'kind': 'recommended', 'version': '0.1.9'})
                                recommend.assert_called_once()
                            self.assertEqual(connection_state(), before)
                            expected = {
                                'idle': f'检查更新（v{GUI_VERSION}）',
                                'failed': '检查更新失败，点击重试',
                                'available':
                                    f'发现新版本 (v{GUI_VERSION} -> v0.1.9)',
                            }[outcome]
                            self.assertEqual(action.text(), expected)
                            self.assertTrue(action.isEnabled())
                            self.assertEqual(info.call_count, int(manual and outcome != 'available'))

    def test_busy_update_operations_do_not_overwrite_connection_errors(self):
        stub = self._stub_updater()
        stub.state = 'downloading'
        page = self.window.dashboard_page
        page.set_error('连接失败，请稍后重试')
        before = (page.error, page.orb.color, page.orb.toolTip(),
                  self.window.tray.tray.toolTip())
        with patch.object(stub, 'start_check', return_value=False), \
                patch.object(stub, 'start_download', return_value=False), \
                patch.object(QMessageBox, 'information') as info:
            self.window._check_updates(manual=True)
            self.window._start_download({'version': '0.1.9', 'asset': {'url': 'https://x/y.zip'}})
        self.assertEqual(info.call_count, 2)
        self.assertEqual((page.error, page.orb.color, page.orb.toolTip(),
                          self.window.tray.tray.toolTip()), before)
        self.assertFalse(self.window._checking_updates)
        self.assertIsNone(self.window._download_dialog)

    def test_repeated_checks_keep_manual_result_notification(self):
        stub = self._stub_updater()
        with patch.object(QMessageBox, 'information') as info:
            self.window._check_updates(manual=True)
            self.window._check_updates()  # A scheduled check must not replace the manual request.
            self.window._check_updates(manual=True)
            self.window._on_updater_state('idle')
        self.assertEqual(stub.check_calls, 1)
        info.assert_called_once()
        self.assertTrue(self.window.tray.check_update_action.isEnabled())

    def test_apply_update_commits_and_clears_pending(self):
        stub = self._stub_updater()
        stub.state = 'ready'
        self.window._apply_update()
        self.assertEqual(stub.commit_calls, 1)
        self.assertFalse(self.window._apply_pending)

    def test_apply_update_deferred_stays_running(self):
        stub = self._stub_updater()
        stub.commit_result = 'deferred'
        with patch.object(QMessageBox, 'information') as info:
            self.window._apply_update()
        self.assertEqual(stub.commit_calls, 1)
        self.assertFalse(self.window._apply_pending)
        info.assert_called_once()

    def test_apply_update_error_falls_back_to_manual(self):
        stub = self._stub_updater()
        stub.commit_result = RuntimeError('boom')
        with patch.object(QMessageBox, 'critical') as critical, \
                self.assertLogs('gui.app', level='ERROR') as logs:
            self.window._apply_update()
        self.assertEqual(stub.commit_calls, 1)
        self.assertFalse(self.window._apply_pending)
        critical.assert_called_once()
        self.assertEqual(critical.call_args.args[2],
                         '更新未能完成，请手动下载并安装新版本。')
        self.assertIn('RuntimeError: boom', '\n'.join(logs.output))

    def test_apply_update_cancelled_while_capturing_stays(self):
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        session = self.client.sessions_payload['sessions'][0]
        self.controller.do_start_capture(session)
        stub = self._stub_updater()
        with patch.object(QMessageBox, 'question',
                          return_value=QMessageBox.StandardButton.No):
            self.window._apply_update()
        self.assertEqual(stub.commit_calls, 0)
        self.assertFalse(self.window._apply_pending)
        self.assertFalse(self.window._quit_pending)

    def test_forced_update_defers_dialog_until_capture_ends(self):
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        session = self.client.sessions_payload['sessions'][0]
        self.controller.do_start_capture(session)
        self.controller.enter_update_required({'min_supported': '0.1.6'})
        self.assertIsNone(self.window._force_dialog)
        self.controller.job.finish()
        self.controller.poll_capture_stats()
        self.assertIsNotNone(self.window._force_dialog)
        self.window._close_force_dialog()

    def test_forced_available_enters_required_and_shows_dialog(self):
        self._stub_updater()
        self.window._on_update_available({
            'kind': 'forced', 'version': '0.1.7', 'min_supported': '0.1.6',
            'asset': {'url': 'https://x/y.zip'}, 'notes_url': ''})
        self.assertEqual(self.controller.state, 'update_required')
        self.assertIsNotNone(self.window._force_dialog)
        self.window._close_force_dialog()

    def test_forced_without_asset_keeps_manual_download_enabled(self):
        self._stub_updater()
        self.window._on_update_available({
            'kind': 'forced', 'version': '0.1.7', 'min_supported': '0.1.7',
            'asset': None, 'notes_url': ''})
        dialog = self.window._force_dialog
        self.assertIsNotNone(dialog)
        self.assertFalse(dialog.update_button.isVisibleTo(dialog))
        self.assertTrue(dialog.download_button.isVisibleTo(dialog))
        self.assertTrue(dialog.download_button.isEnabled())
        self.window._close_force_dialog()

    def test_forced_quit_button_closes_dialog_and_quits(self):
        self._stub_updater()
        self.window._on_update_available({
            'kind': 'forced', 'version': '0.1.7', 'min_supported': '0.1.6',
            'asset': {'url': 'https://x/y.zip'}, 'notes_url': ''})
        dialog = self.window._force_dialog
        self.assertIsNotNone(dialog)
        with patch.object(self.window._app, 'quit') as quit_mock:
            dialog.quit_button.click()
        quit_mock.assert_called_once()
        self.assertFalse(dialog.isVisible())
        self.assertIsNone(self.window._force_dialog)

    def test_app_quit_closes_forced_dialog(self):
        self._stub_updater()
        self.window._on_update_available({
            'kind': 'forced', 'version': '0.1.7', 'min_supported': '0.1.6',
            'asset': {'url': 'https://x/y.zip'}, 'notes_url': ''})
        dialog = self.window._force_dialog
        self.assertIsNotNone(dialog)
        with patch.object(self.window, '_request_quit', return_value=True):
            self.window.eventFilter(self.window._app, QEvent(QEvent.Type.Quit))
        self.assertFalse(dialog.isVisible())
        self.assertIsNone(self.window._force_dialog)

    def test_recommended_available_defers_while_capturing(self):
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        session = self.client.sessions_payload['sessions'][0]
        self.controller.do_start_capture(session)
        self._stub_updater()
        decision = {'kind': 'recommended', 'version': '0.1.7',
                    'asset': {'url': 'https://x/y.zip'}, 'notes_url': ''}
        self.window._on_update_available(decision)
        self.assertIsNone(self.window._recommended_dialog)
        self.controller.job.finish()
        self.controller.poll_capture_stats()
        self.assertIsNotNone(self.window._recommended_dialog)
        self.window._close_recommended_dialog()

    def test_settings_saves_auto_connect_and_hides_server_url(self):
        self.login_with_stored_token()
        self.window.tray.settings_action.trigger()
        page = self.window.settings_page
        self.assertFalse(hasattr(page, 'url_edit'))
        texts = [label.text() for label in page.findChildren(QLabel)]
        self.assertNotIn('服务器', texts)
        page.auto_checkbox.setChecked(True)
        page._emit_saved()
        self.assertTrue(config_mod.load_state(self.store)['auto_connect'])
        self.assertEqual(self.controller.state, 'listing')
        self.assertEqual(self.controller.server_url,
                         config_mod.DEFAULT_SERVER_URL)
        self.assertEqual(self.controller.token, 'dt-x')

    def test_settings_save_keeps_stored_server_and_token(self):
        config_mod.save_server_url(self.store, 'https://custom.internal')
        self.login_with_stored_token()
        self.controller.do_edit_server()
        self.window.settings_page.auto_checkbox.setChecked(True)
        self.window.settings_page._emit_saved()
        self.assertEqual(self.controller.server_url, 'https://custom.internal')
        self.assertEqual(self.controller.token, 'dt-x')
        self.assertEqual(self.controller.state, 'listing')

    def test_closing_settings_restores_previous_state(self):
        self.login_with_stored_token()
        self.window.tray.settings_action.trigger()
        self.assertEqual(self.controller.state, 'settings')
        self.window.settings_dialog.reject()
        self.assertEqual(self.controller.state, 'listing')
        self.assertIsInstance(self.window.stack.currentWidget(), DashboardPage)

        self.controller.do_poll_sessions()
        session = self.client.sessions_payload['sessions'][0]
        self.controller.do_start_capture(session)
        self.assertEqual(self.controller.state, 'capturing')
        self.controller.do_edit_server()
        self.window.settings_dialog.reject()
        self.assertEqual(self.controller.state, 'capturing')

    def test_restore_defaults_updates_form_and_saves_on_done(self):
        config_mod.save_server_url(self.store, 'https://custom.internal')
        self.login_with_stored_token()
        self.controller.do_edit_server()
        page = self.window.settings_page
        page.auto_checkbox.setChecked(False)
        page.show_error('invalid settings')
        self.assertEqual(page.restore_button.text(), '恢复默认')
        page.restore_button.click()
        self.assertTrue(page.auto_checkbox.isChecked())
        self.assertEqual(page.error_label.text(), '')
        self.assertFalse(config_mod.auto_connect_enabled(self.store))
        page._emit_saved()
        self.assertTrue(config_mod.auto_connect_enabled(self.store))
        self.assertEqual(self.controller.server_url, 'https://custom.internal')
        self.assertEqual(self.controller.token, 'dt-x')

    def test_developer_server_override_used_for_connection(self):
        config_mod.save_server_url(self.store, 'https://custom.internal')
        self.login_with_stored_token()
        with patch.dict(os.environ,
                        {config_mod.SERVER_URL_ENV: 'https://dev.internal/'}):
            self.assertEqual(self.controller.server_url, 'https://dev.internal')
        self.assertEqual(self.controller.server_url, 'https://custom.internal')

    def test_single_session_discovery_requires_no_selection(self):
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        page = self.window.dashboard_page
        self.assertEqual(page.session['session_id'], 's-1')
        self.assertEqual(page.status_label.text(), '会议已就绪')
        self.assertTrue(page.connect_button.isVisibleTo(page))
        self.assertIn('Kai Han', page.identity.text())
        self.assertEqual(page.meeting_label.text(), '周会 · 111')
        seen = []
        page.connect_clicked.connect(seen.append)
        page.connect_button.click()
        self.assertEqual(seen[0]['session_id'], 's-1')

    def test_halo_background_covers_native_stack_between_labels(self):
        self.window.stack.setStyleSheet('QStackedWidget { background: #ececec; }')
        self.login_with_stored_token()
        self.window.show()
        self.app.processEvents()
        page = self.window.dashboard_page
        image = self.window.stack.grab().toImage()
        scale = image.devicePixelRatio()
        for field in (page.status_label, page.meeting_label, page.footer):
            y = round(field.geometry().center().y() * scale)
            x = round((field.x() + 4) * scale)
            self.assertEqual(image.pixelColor(3, y).name(), '#ffffff')
            if field is not page.footer:
                self.assertEqual(image.pixelColor(x, y), image.pixelColor(3, y))

    def test_halo_long_meeting_title_and_settings(self):
        self.login_with_stored_token()
        self.window.show()
        page = self.window.dashboard_page
        title = '<b>周会</b>' * 70
        self.client.sessions_payload['sessions'][0]['title'] = title
        self.controller.do_poll_sessions()
        self.app.processEvents()
        self.assertIn(title, self.window.tray.tray.toolTip())
        self.assertIn('…', page.meeting_label.text())
        self.assertTrue(page.rect().contains(page.footer.geometry()))
        self.assertTrue(page.rect().contains(page.meeting_label.geometry()))
        page.settings_button.click()
        self.assertTrue(self.window.settings_dialog.isVisible())

    def test_manual_capture_forces_mic_and_green_follows_loopback(self):
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        session = self.client.sessions_payload['sessions'][0]
        job = self.controller.do_start_capture(session)
        self.assertTrue(job.args['mic'])
        self.assertFalse(session['recorder_command_args']['mic'])
        page = self.window.dashboard_page
        self.assertEqual(self.window.stack.currentWidget(), page)
        self.assertEqual(page.status_label.text(), '连接中…')
        self.controller.poll_capture_stats()
        self.assertEqual(page.status_label.text(), '已上线')
        self.assertEqual(page.orb.color, '#38a976')
        self.assertEqual(page.orb.toolTip(), '')
        job.mic_state = 'muted'
        self.controller.poll_capture_stats()
        self.assertEqual(page.orb.mic_state, 'muted')
        self.assertEqual(page.orb.toolTip(), '')
        self.assertTrue(page.orb.show_mic)
        job.mic_state = 'unknown'
        self.controller.poll_capture_stats()
        self.assertEqual(page.orb.color, '#38a976')
        self.assertEqual(page.status_label.text(), '已上线')
        # The mic is auxiliary: losing its uplink must not turn the orb red.
        job.mic_connected = False
        job.mic_reconnects = 1
        self.controller.poll_capture_stats()
        self.assertEqual(page.orb.color, '#38a976')
        self.assertEqual(page.status_label.text(), '已上线')
        self.assertEqual(page.orb.toolTip(), '')
        job.mic_uplink_stopped = True
        self.controller.poll_capture_stats()
        self.assertEqual(page.orb.toolTip(), '')
        self.assertEqual(page.orb.color, '#38a976')
        job.mic_uplink_stopped = False
        job.mic_connected = True
        job.mic_state = 'no_device'
        self.controller.poll_capture_stats()
        self.assertEqual(page.status_label.text(), '设备不可用')
        job.mic_state = 'open'
        job.loopback_connected = False
        self.controller.poll_capture_stats()
        self.assertEqual(page.orb.color, '#407aab')
        self.assertEqual(page.status_label.text(), '连接中…')
        job.finish()
        self.controller.poll_capture_stats()
        self.assertEqual(page.status_label.text(), '会议已就绪')

    def test_green_requires_meeting_presence(self):
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        session = self.client.sessions_payload['sessions'][0]
        job = self.controller.do_start_capture(session)
        page = self.window.dashboard_page
        # Loopback uplink is up (Windows attaches to the always-open Feishu
        # process) but no meeting window exists yet: not green.
        job.in_meeting = False
        self.controller.poll_capture_stats()
        self.assertEqual(page.orb.color, '#b7c0ca')
        self.assertEqual(page.status_label.text(), '等待开会')
        self.assertFalse(page.connected)
        # Entering a Feishu meeting flips the orb green.
        job.in_meeting = True
        self.controller.poll_capture_stats()
        self.assertEqual(page.orb.color, '#38a976')
        self.assertEqual(page.status_label.text(), '已上线')
        self.assertTrue(page.connected)
        # Losing the meeting window reddens it again even while still uploading.
        job.in_meeting = False
        self.controller.poll_capture_stats()
        self.assertEqual(page.orb.color, '#b7c0ca')
        self.assertEqual(page.status_label.text(), '等待开会')
        job.finish()

    def test_green_falls_back_when_meeting_signal_missing(self):
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        page = self.window.dashboard_page
        session = self.client.sessions_payload['sessions'][0]
        page.start_run(session)
        # Older recorder/no mic source: no in_meeting key, keep loopback-only.
        page.update_stats({'state': 'running', 'session_id': session['session_id'],
                           'sources': {'loopback': {'connected': True},
                                       'mic': {'capture': {'state': 'open'}}}})
        self.assertEqual(page.orb.color, '#38a976')
        self.assertEqual(page.status_label.text(), '已上线')

    def test_mic_detector_failure_does_not_redden_working_loopback(self):
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        session = self.client.sessions_payload['sessions'][0]
        page = self.window.dashboard_page
        page.start_run(session)
        for source in ('error', 'stale', 'stopped', 'route'):
            with self.subTest(source=source):
                page.update_stats({
                    'state': 'running', 'session_id': session['session_id'],
                    'sources': {'loopback': {'connected': True},
                                'mic': {'capture': {'state': 'unknown',
                                                    'in_meeting': False,
                                                    'source': source}}}})
                self.assertEqual(page.orb.color, '#38a976')
                self.assertEqual(page.status_label.text(), '已上线')
        # A real "no meeting window" reading still prevents a green halo (T30).
        page.update_stats({
            'state': 'running', 'session_id': session['session_id'],
            'sources': {'loopback': {'connected': True},
                        'mic': {'capture': {'state': 'unknown',
                                            'in_meeting': False,
                                            'source': 'none'}}}})
        self.assertEqual(page.orb.color, '#b7c0ca')
        self.assertEqual(page.status_label.text(), '等待开会')

    def test_offline_poll_failure_does_not_redden_working_capture(self):
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        session = self.client.sessions_payload['sessions'][0]
        job = self.controller.do_start_capture(session)
        page = self.window.dashboard_page
        self.controller.poll_capture_stats()
        self.assertEqual(page.orb.color, '#38a976')
        self.client.sessions_error = NetworkError('advisor 502')
        self.controller.do_poll_sessions()
        self.assertTrue(self.controller.offline)
        self.assertIs(self.controller.job, job)  # still uploading
        self.assertEqual(page.orb.color, '#38a976')
        self.assertEqual(page.status_label.text(), '已上线')
        self.client.sessions_error = None
        self.controller.do_poll_sessions()
        self.assertFalse(self.controller.offline)
        job.finish()

    def test_stale_error_cleared_by_healthy_stats(self):
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        session = self.client.sessions_payload['sessions'][0]
        job = self.controller.do_start_capture(session)
        page = self.window.dashboard_page
        page.set_error('连接失败，请稍后重试')
        self.assertEqual(page.orb.color, '#d8645e')
        self.controller.poll_capture_stats()
        self.assertEqual(page.error, '')
        self.assertEqual(page.orb.color, '#38a976')
        self.assertEqual(page.status_label.text(), '已上线')
        job.finish()

    def test_capture_finish_after_session_ended_does_not_leave_stale_error(self):
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        session = self.client.sessions_payload['sessions'][0]
        job = self.controller.do_start_capture(session)
        page = self.window.dashboard_page
        self.client.sessions_payload = {
            'user': self.client.sessions_payload['user'], 'sessions': []}
        self.controller.do_poll_sessions()
        self.assertIsNone(page.session)
        job.finish(exit_code=3)
        self.controller.poll_capture_stats()
        self.assertEqual(page.error, '')
        self.assertEqual(page.orb.color, '#b7c0ca')
        self.assertEqual(page.status_label.text(), '等待飞书会话')
        self.assertNotIn('连接失败', self.window.tray.tray.toolTip())

    def test_capture_finish_error_stays_visible_while_session_exists(self):
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        session = self.client.sessions_payload['sessions'][0]
        job = self.controller.do_start_capture(session)
        page = self.window.dashboard_page
        job.finish(exit_code=3)
        self.controller.poll_capture_stats()
        self.assertEqual(page.error, '连接失败，请稍后重试')
        self.assertEqual(page.orb.color, '#d8645e')
        self.controller.do_poll_sessions()
        self.assertEqual(page.error, '连接失败，请稍后重试')
        self.assertEqual(page.orb.color, '#d8645e')

    def test_multiple_session_error_clears_when_sessions_disappear(self):
        self.login_with_stored_token()
        user = self.client.sessions_payload['user']
        session = self.client.sessions_payload['sessions'][0]
        self.client.sessions_payload = {
            'user': user,
            'sessions': [session, dict(session, session_id='s-2')]}
        self.controller.do_poll_sessions()
        page = self.window.dashboard_page
        self.assertEqual(page.error, '发现多个会话，请检查服务状态')
        self.assertEqual(page.orb.color, '#d8645e')
        self.client.sessions_payload = {'user': user, 'sessions': []}
        self.controller.do_poll_sessions()
        self.assertEqual(page.error, '')
        self.assertEqual(page.orb.color, '#b7c0ca')

    def test_auto_connection_attempts_once(self):
        config_mod.save_auto_connect(self.store, True)
        self.window.dashboard_page.set_auto_connect(True)
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        job = self.controller.job
        self.assertIsNotNone(job)
        self.assertEqual(self.window.dashboard_page.connect_button.text(), '停止本次连接')
        self.assertTrue(self.window.tray.disconnect_action.isVisible())
        self.assertTrue(self.window.tray.disconnect_action.isEnabled())
        job.finish()
        self.controller.poll_capture_stats()
        self.controller.do_poll_sessions()
        self.assertIsNone(self.controller.job)

    def test_manual_button_only_available_after_local_meeting_confirmation(self):
        self.controller.local_presence = lambda: False
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        page = self.window.dashboard_page
        self.assertTrue(page.connect_button.isHidden())
        self.assertFalse(self.window.tray.connect_action.isEnabled())
        self.assertEqual(page.status_label.text(), '等待进入目标会议')
        self.controller.local_presence = lambda: True
        self.controller.do_poll_sessions()
        self.assertFalse(page.connect_button.isHidden())
        self.assertTrue(self.window.tray.connect_action.isEnabled())

    def test_stop_and_reconnect_across_dashboard_and_tray(self):
        config_mod.save_auto_connect(self.store, True)
        page = self.window.dashboard_page
        page.set_auto_connect(True)
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        self.controller.poll_capture_stats()
        self.assertEqual(page.status_label.text(), '已上线')
        page.connect_button.click()
        self.assertTrue(self.controller.job.stop_requested)
        self.assertEqual(page.status_label.text(), '正在停止…')
        self.controller.poll_capture_stats()
        self.controller.do_permissions_ready()
        self.assertIsNone(self.controller.job)
        self.assertEqual(page.status_label.text(), '本次已停止')
        self.assertEqual(page.connect_button.text(), '重新连接')
        self.assertTrue(config_mod.auto_connect_enabled(self.store))
        self.controller.run_async = lambda work: work()
        self.window.tray.connect_action.trigger()
        self.assertIsNotNone(self.controller.job)
        self.assertEqual(self.window.tray.disconnect_action.text(), '停止本次连接')
        self.window.tray.disconnect_action.trigger()
        self.controller.poll_capture_stats()
        self.assertIsNone(self.controller.job)
        page.connect_button.click()
        self.assertTrue(self.controller.capturing)

    def test_auto_connects_by_default_without_a_saved_preference(self):
        self.store.delete(config_mod.KEY_AUTO_CONNECT)
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        self.assertIsNotNone(self.controller.job)

    def test_waiting_displays_and_starts_only_after_running(self):
        for auto_connect in (False, True):
            with self.subTest(auto_connect=auto_connect):
                config_mod.save_auto_connect(self.store, auto_connect)
                session = self.client.sessions_payload['sessions'][0]
                args = session['recorder_command_args']
                session.update(phase='waiting', recorder_command_args=None)
                self.login_with_stored_token()
                self.controller.do_poll_sessions()
                page = self.window.dashboard_page
                self.assertEqual(page.session['session_id'], 's-1')
                self.assertEqual(page.status_label.text(), '等待进入目标会议')
                self.assertEqual(page.orb.color, '#b7c0ca')
                self.assertEqual(page.orb.toolTip(), '')
                self.assertFalse(page.connect_button.isEnabled())
                self.assertFalse(self.window.tray.connect_action.isEnabled())
                self.assertIsNone(self.controller.do_start_capture(session))
                self.assertIsNone(self.controller.job)
                session.update(phase='running', recorder_command_args=args)
                self.controller.do_poll_sessions()
                self.assertEqual(self.controller.job is not None, auto_connect)

    def test_waiting_and_running_sessions_block_arbitrary_choice(self):
        config_mod.save_auto_connect(self.store, True)
        self.client.sessions_payload['sessions'].append({
            'session_id': 's-waiting', 'phase': 'waiting',
            'recorder_command_args': None})
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        self.assertIsNone(self.controller.job)
        self.assertIsNone(self.window.dashboard_page.session)
        self.assertIn('多个会话', self.window.dashboard_page.status_label.text())

    def test_pause_stops_without_auto_resuming(self):
        config_mod.save_auto_connect(self.store, True)
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        job = self.controller.job
        self.client.sessions_payload['sessions'][0]['phase'] = 'paused'
        self.controller.do_poll_sessions()
        self.assertTrue(job.stop_requested)
        self.controller.poll_capture_stats()
        self.client.sessions_payload['sessions'][0]['phase'] = 'running'
        self.controller.do_poll_sessions()
        self.assertIsNone(self.controller.job)

    def test_multiple_sessions_stop_and_block_arbitrary_choice(self):
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        job = self.controller.do_start_capture(self.client.sessions_payload['sessions'][0])
        self.client.sessions_payload['sessions'] *= 2
        self.controller.do_poll_sessions()
        self.assertTrue(job.stop_requested)
        self.assertIsNone(self.window.dashboard_page.session)
        self.assertIn('多个会话', self.window.dashboard_page.status_label.text())

    def test_auto_mode_can_be_turned_off_while_connected(self):
        config_mod.save_auto_connect(self.store, True)
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        self.controller.do_edit_server()
        self.assertEqual(self.controller.state, 'settings')
        self.assertTrue(self.window.settings_page.restore_button.isEnabled())
        self.window.settings_page.auto_checkbox.setChecked(False)
        self.window.settings_page._emit_saved()
        self.assertEqual(self.controller.state, 'capturing')
        self.assertFalse(config_mod.load_state(self.store)['auto_connect'])
        self.assertFalse(self.window.dashboard_page.connect_button.isHidden())
        self.assertTrue(self.window.tray.disconnect_action.isVisible())
        self.assertTrue(self.window.tray.disconnect_action.isEnabled())

    def test_main_window_keeps_fixed_size_across_login_monitor_and_restore(self):
        self.window.show()
        initial_size = self.window.size()
        frame = self.window.frameGeometry()
        self.assertEqual(frame.width(), WINDOW_WIDTH)
        self.assertEqual(frame.height(), WINDOW_HEIGHT)
        self.assertEqual(self.window.windowTitle(), '会参谋')
        self.controller.do_boot()
        self.assertEqual(self.window.size(), initial_size)
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        self.assertEqual(self.window.size(), initial_size)
        self.window.resize(600, 400)
        self.assertEqual(self.window.size(), initial_size)
        self.assertEqual(self.window.minimumSize(), initial_size)
        self.assertEqual(self.window.maximumSize(), initial_size)
        self.window.hide()
        self.window._show_from_tray()
        self.app.processEvents()
        self.assertEqual(self.window.size(), initial_size)
        page = self.window.dashboard_page
        self.assertTrue(page.orb.isVisible())
        self.assertTrue(page.status_label.isVisible())
        self.assertTrue(page.connect_button.isVisible())
        self.controller.do_logout()
        self.assertEqual(self.controller.state, 'login')
        self.assertEqual(self.window.size(), initial_size)

    def test_close_hides_and_preserves_connection_on_both_platforms(self):
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        for use_tray in (False, True):
            for connected in (False, True):
                with self.subTest(use_tray=use_tray, connected=connected), \
                        patch('gui.app.platforms.minimize_to_tray', return_value=use_tray), \
                        patch.object(self.window.tray, 'ensure_visible', return_value=True), \
                        patch.object(self.app, 'quit') as quit_mock:
                    job = (self.controller.do_start_capture(
                        self.client.sessions_payload['sessions'][0]) if connected else None)
                    self.window.show()
                    self.window.close()
                    self.assertFalse(self.window.isVisible())
                    self.assertTrue(self.window._hidden_to_tray)
                    self.assertFalse(self.app.quitOnLastWindowClosed())
                    self.assertEqual(self.controller.capturing, connected)
                    self.assertTrue(self.window._session_timer.isActive())
                    self.assertFalse(self.window._quit_pending)
                    quit_mock.assert_not_called()
                    self.window._show_from_tray()
                    self.assertTrue(self.window.isVisible())
                    if job is not None:
                        self.assertFalse(job.stop_requested)
                        self.controller.do_stop_capture()
                        self.controller.poll_capture_stats()

    def test_close_without_tray_minimizes_and_keeps_connection(self):
        self.login_with_stored_token()
        for connected in (False, True):
            with self.subTest(connected=connected), \
                    patch('gui.app.platforms.minimize_to_tray', return_value=True), \
                    patch.object(self.window.tray, 'ensure_visible', return_value=False), \
                    patch('gui.app.platforms.restore_taskbar_presence',
                          return_value=True) as restore:
                job = (self.controller.do_start_capture(
                    self.client.sessions_payload['sessions'][0]) if connected else None)
                self.window.showNormal()
                self.window.close()
                restore.assert_called_once_with(self.window)
                self.assertTrue(self.window.isMinimized())
                self.assertFalse(self.window._hidden_to_tray)
                self.assertFalse(self.window._quit_pending)
                self.assertEqual(self.controller.capturing, connected)
                if job is not None:
                    self.assertFalse(job.stop_requested)

    def test_close_during_login_keeps_login_polling(self):
        self.controller.do_boot()
        self.window.show()
        with patch('gui.app.platforms.minimize_to_tray', return_value=False):
            self.window.close()
        self.assertFalse(self.window.isVisible())
        self.assertEqual(self.controller.state, 'login')
        self.assertTrue(self.window._login_timer.isActive())
        self.assertFalse(self.controller.quitting)

    def test_revoked_login_stops_connection_and_stays_on_login(self):
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        job = self.controller.do_start_capture(self.client.sessions_payload['sessions'][0])
        self.client.sessions_error = ApiError(401, 'bad_token', 'x')
        self.controller.do_poll_sessions()
        self.assertTrue(job.stop_requested)
        self.assertEqual(self.controller.state, 'login')
        self.controller.poll_capture_stats()
        self.assertEqual(self.controller.state, 'login')

    def test_visible_copy_avoids_sensitive_terms(self):
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        self.controller.do_start_capture(self.client.sessions_payload['sessions'][0])
        self.controller.poll_capture_stats()
        labels = [w.text() for w in self.window.dashboard_page.findChildren(QLabel)]
        buttons = [w.text() for w in self.window.dashboard_page.findChildren(QPushButton)]
        self.assertNotIn('采集', ' '.join(labels + buttons))
        self.assertNotIn('声音', ' '.join(labels + buttons))

    def test_mute_slash_is_drawn_only_for_muted_state(self):
        orb = StatusOrb()
        orb.show()
        self.addCleanup(orb.close)

        def red_pixels(state):
            orb.set_state('#38a976', show_mic=True, mic_state=state)
            self.app.processEvents()
            image = orb.grab().toImage()
            return sum(1 for y in range(image.height()) for x in range(image.width())
                       if (pixel := image.pixelColor(x, y)).red() > 170 and
                       pixel.red() > pixel.green() * 1.4 and
                       pixel.red() > pixel.blue() * 1.4)

        self.assertGreater(red_pixels('muted'), 20)
        self.assertEqual(red_pixels('open'), 0)

    def test_minimize_stays_native_and_does_not_auto_restore_on_tray_platforms(self):
        with patch('gui.app.platforms.minimize_to_tray', return_value=True), \
                patch.object(self.window.tray, 'ensure_visible',
                             return_value=True) as ensure_tray:
            self.window.show()
            self.app.processEvents()
            self.window.showMinimized()
            self.app.processEvents()
            self.assertTrue(self.window.isMinimized())
            self.assertFalse(self.window._hidden_to_tray)
            self.window._show_from_tray()
            self.app.processEvents()
            self.assertFalse(self.window.isMinimized())
        ensure_tray.assert_not_called()

    def test_hidden_to_tray_restores_from_tray_not_activation(self):
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        job = self.controller.do_start_capture(
            self.client.sessions_payload['sessions'][0])
        with patch('gui.app.platforms.minimize_to_tray', return_value=True), \
                patch.object(self.window.tray, 'ensure_visible', return_value=True):
            self.window.show()
            self.window.close()
            self.assertFalse(self.window.isVisible())
            self.assertTrue(self.window._hidden_to_tray)
            self.app.processEvents()
            self.assertFalse(self.window.isVisible())
            self.window._show_from_tray()
            self.app.processEvents()
            self.assertTrue(self.window.isVisible())
            self.assertFalse(self.window._hidden_to_tray)
            self.assertIs(self.controller.job, job)
            self.assertFalse(job.stop_requested)
            self.controller.do_stop_capture()

    def test_macos_minimize_stays_native_and_restores_orb_twice(self):
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        job = self.controller.do_start_capture(self.client.sessions_payload['sessions'][0])
        self.controller.poll_capture_stats()
        self.window.show()
        self.app.processEvents()
        with patch('gui.app.platforms.minimize_to_tray', return_value=False), \
                patch.object(self.window.tray, 'ensure_visible') as ensure_tray:
            for _ in range(2):
                self.window.showMinimized()
                self.app.processEvents()
                self.assertTrue(self.window.isMinimized())
                self.assertFalse(self.window._hidden_to_tray)
                self.window._show_from_tray()
                self.app.processEvents()
                self.assertFalse(self.window.isMinimized())
                orb = self.window.dashboard_page.orb
                self.assertTrue(orb.isVisible())
                center = orb.grab().toImage().pixelColor(56, 56)
                self.assertGreater(center.green(), center.red() * 1.3)
                self.assertIs(self.controller.job, job)
                self.assertFalse(job.stop_requested)
            ensure_tray.assert_not_called()

    def test_hidden_window_stays_hidden_when_opening_settings(self):
        self.login_with_stored_token()
        job = self.controller.do_start_capture(self.client.sessions_payload['sessions'][0])
        self.window.show()
        with patch('gui.app.platforms.minimize_to_tray', return_value=False):
            self.window.close()
            self.assertTrue(self.window._hidden_to_tray)
            self.window._open_settings()
            self.app.processEvents()
        self.assertTrue(self.window.settings_dialog.isVisible())
        self.assertFalse(self.window.isVisible())
        self.assertTrue(self.window._hidden_to_tray)
        self.assertIs(self.controller.job, job)
        self.assertFalse(job.stop_requested)

    def test_show_event_hides_top_level_windows_from_taskbar(self):
        with patch('gui.app.platforms.hide_from_taskbar', return_value=True) as hide:
            self.window.eventFilter(self.window, QEvent(QEvent.Type.Show))
        hide.assert_called_once_with(self.window)
        tool = QWidget(self.window, Qt.WindowType.Tool)
        with patch('gui.app.platforms.hide_from_taskbar', return_value=True) as hide:
            self.window.eventFilter(tool, QEvent(QEvent.Type.Show))
        hide.assert_not_called()

    def test_macos_menu_bar_actions_activate_app_to_foreground(self):
        self.window.show()
        with patch('gui.app.QApplication.platformName', return_value='cocoa'), \
                patch('gui.app.platforms.activate_application') as activate:
            self.window._show_from_tray()
            self.assertEqual(activate.call_count, 1)
            self.window._open_settings()
            self.assertEqual(activate.call_count, 2)
        self.window.settings_dialog.hide()

    def test_dashboard_state_drives_tray_tooltip(self):
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        self.assertIn('会议已就绪', self.window.tray.tray.toolTip())
        self.assertIn('周会', self.window.tray.tray.toolTip())

    def test_tray_connect_and_disconnect_actions(self):
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        self.window._tray_connect()
        job = self.controller.job
        self.assertIsNone(job)  # run_async is disabled in tests
        self.controller.run_async = lambda work: work()
        self.window._tray_connect()
        job = self.controller.job
        self.assertIsNotNone(job)
        self.window.tray.disconnect_action.trigger()
        self.assertTrue(job.stop_requested)

    def test_first_tray_hint_is_shown_once(self):
        with patch.object(self.window.tray, 'show_hint',
                          return_value=True) as hint:
            self.window._after_hide()
            self.assertTrue(config_mod.tray_hint_shown(self.store))
            self.window._after_hide()
        hint.assert_called_once()

    def test_quit_allowed_when_idle(self):
        self.assertTrue(self.window._request_quit())
        self.assertFalse(self.window._quit_pending)

    def test_update_restart_confirm_can_cancel_while_connected(self):
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        job = self.controller.do_start_capture(
            self.client.sessions_payload['sessions'][0])
        with patch('gui.app.QMessageBox.question',
                   return_value=QMessageBox.StandardButton.No):
            self.assertFalse(self.window._request_quit(confirm=True))
        self.assertFalse(job.stop_requested)
        self.assertFalse(self.window._quit_pending)

    def test_tray_quit_stops_without_confirmation_and_defers(self):
        self.login_with_stored_token()
        self.controller.do_poll_sessions()
        job = self.controller.do_start_capture(
            self.client.sessions_payload['sessions'][0])
        with patch('gui.app.QMessageBox.question') as question, \
                patch.object(self.app, 'quit') as quit_mock:
            self.window.tray.quit_action.trigger()
            question.assert_not_called()
            quit_mock.assert_not_called()
            self.window._poll_quit()
            quit_mock.assert_called_once()
        self.assertTrue(self.window._quitting)
        self.assertTrue(job.stop_requested)
        self.assertTrue(self.window._quit_pending)
        self.assertFalse(self.window._quit_timer.isActive())

    def test_app_quit_stops_and_defers_without_confirmation(self):
        self.login_with_stored_token()
        job = self.controller.do_start_capture(self.client.sessions_payload['sessions'][0])
        with patch('gui.app.QMessageBox.question') as question:
            self.assertTrue(self.window.eventFilter(self.app, QEvent(QEvent.Type.Quit)))
        question.assert_not_called()
        self.assertTrue(job.stop_requested)
        self.assertTrue(self.window._quit_pending)
        self.assertTrue(self.window._quit_timer.isActive())

    def test_repeated_quit_waits_for_stop_and_has_bounded_timeout(self):
        self.login_with_stored_token()
        session = self.client.sessions_payload['sessions'][0]
        job = self.controller.do_start_capture(session)
        with patch.object(job, 'request_stop') as stop, \
                patch.object(self.app, 'quit') as quit_mock, \
                patch('gui.app.QMessageBox.question') as question:
            self.window._tray_quit()
            self.window._tray_quit()
            self.assertTrue(self.window.eventFilter(self.app, QEvent(QEvent.Type.Quit)))
            self.assertIsNone(self.controller.do_start_capture(session))
            for _ in range(59):
                self.window._poll_quit()
            quit_mock.assert_not_called()
            self.window._poll_quit()
            quit_mock.assert_called_once()
        question.assert_not_called()
        stop.assert_called_once()
        self.assertTrue(self.window._quitting)
        self.assertFalse(self.window._quit_timer.isActive())

    def test_pending_quit_blocks_reconnect_and_late_update_prompts(self):
        self.login_with_stored_token()
        self.controller.do_start_capture(self.client.sessions_payload['sessions'][0])
        config_mod.save_auto_connect(self.store, True)
        self.window._request_quit()
        self.controller.poll_capture_stats()
        self.assertIsNone(self.controller.job)
        self.controller.do_poll_sessions()  # A poll already in flight when quitting.
        self.assertIsNone(self.controller.job)
        with patch.object(QMessageBox, 'question') as question, \
                patch.object(QMessageBox, 'warning') as warning, \
                patch.object(QMessageBox, 'information') as info:
            self.window._on_update_ready({'decision': {'kind': 'recommended'}})
            self.window._on_update_failed({'stage': 'download', 'error': 'test'})
        question.assert_not_called()
        warning.assert_not_called()
        info.assert_not_called()

    def test_idle_tray_exit_allows_real_window_close(self):
        self.window.show()
        with patch.object(self.app, 'quit') as quit_mock, \
                patch.object(QMessageBox, 'question') as question:
            self.window.tray.quit_action.trigger()
            self.assertTrue(self.window.close())
        quit_mock.assert_called_once()
        question.assert_not_called()
        self.assertFalse(self.window.isVisible())
        self.assertTrue(self.window._quitting)
        self.assertFalse(self.window._hidden_to_tray)

    def test_update_failure_after_stop_allows_later_explicit_exit(self):
        self.login_with_stored_token()
        self.controller.do_start_capture(self.client.sessions_payload['sessions'][0])
        stub = self._stub_updater()
        stub.commit_result = RuntimeError('boom')
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes), \
                patch.object(QMessageBox, 'critical'), patch.object(self.app, 'quit') as quit_mock:
            self.window._apply_update()
            self.window._poll_quit()
            quit_mock.assert_not_called()
            self.assertFalse(self.window._quit_pending)
            self.assertFalse(self.controller.quitting)
            self.assertTrue(self.window._session_timer.isActive())
            self.window._tray_quit()
            quit_mock.assert_called_once()


class ScriptedClient:
    def __init__(self):
        self.poll_result = {'status': 'pending'}
        self.replace_result = {'status': 'pending'}
        self.sessions_error = None
        self.start_error = None
        self.sessions_payload = {'user': {'open_id': 'ou_A', 'name': 'Kai Han',
                                          'email': 'kai.han@nio.com'},
                                 'sessions': [{'session_id': 's-1', 'meeting_no': '111',
                                               'title': '周会', 'phase': 'running',
                                               'vc_meeting_id': '7723756209014131695',
                                               'started_at': 1_763_000_000.0,
                                               'recorder_command_args': {
                                                   'session': 's-1', 'event': 'c/e',
                                                   'url': 'ws://h:8400/ingest',
                                                   'token': 'st-x', 'mic': False}}]}
        self.notifications_payload = {'notifications': [], 'next_cursor': None}
        self.notifications_error = None
        self.notifications_calls = []
        self.presence_result = {'ok': True}
        self.presence_error = None
        self.presence_calls = []

    def login_start(self, device_name):
        self.device_name = device_name
        if self.start_error is not None:
            raise self.start_error
        return {'login_url': 'https://accounts.feishu.cn/open-apis/authen/v1/'
                             'authorize?client_id=x&state=st',
                'device_code': 'dc-xyz-123456', 'expires_at': 1.0}

    def login_poll(self, device_code):
        if isinstance(self.poll_result, Exception):
            raise self.poll_result
        return dict(self.poll_result)

    def login_replace(self, device_code):
        if isinstance(self.replace_result, Exception):
            raise self.replace_result
        return dict(self.replace_result)

    def sessions(self, token):
        if self.sessions_error is not None:
            raise self.sessions_error
        return self.sessions_payload

    def notifications(self, token, *, after=None, limit=50):
        self.notifications_calls.append((token, after, limit))
        if self.notifications_error is not None:
            raise self.notifications_error
        return dict(self.notifications_payload)

    def presence(self, token, state, meeting_id):
        self.presence_calls.append((token, state, meeting_id))
        if self.presence_error is not None:
            raise self.presence_error
        return dict(self.presence_result)

    def logout(self, token):
        return {'ok': True}


if PYSIDE_READY:
    class StubUpdater(QObject):
        available = Signal(dict)
        progress = Signal(int, int)
        ready = Signal(dict)
        failed = Signal(dict)
        state_changed = Signal(str)

        def __init__(self):
            super().__init__()
            self.state = 'idle'
            self.commit_calls = 0
            self.commit_result = 'applied'
            self.defer_calls = []
            self.check_calls = 0
            self.download_calls = []

        def start_check(self):
            self.check_calls += 1
            return True

        def start_download(self, decision):
            self.download_calls.append(decision)
            return True

        def commit(self):
            self.commit_calls += 1
            if isinstance(self.commit_result, Exception):
                raise self.commit_result
            return self.commit_result

        def defer(self, decision):
            self.defer_calls.append(decision)

        def is_deferred(self, decision):
            return False


class FakeJob:
    def __init__(self, args):
        self.args = dict(args)
        self.session_id = args['session']
        self.state = 'idle'
        self.result = None
        self.stop_requested = False
        self.mic_state = 'open'
        self.mic_connected = True
        self.mic_reconnects = 0
        self.mic_uplink_stopped = False
        self.loopback_connected = True
        self.in_meeting = True
        self._done = __import__('threading').Event()

    def start(self):
        self.state = 'running'

    @property
    def finished(self):
        return self._done.is_set()

    def finish(self, *, exit_code=0):
        self.state = 'stopped'
        self.result = {'session_id': self.session_id, 'exit_code': exit_code,
                       'sources': {}, 'summary': {}}
        self._done.set()

    def request_stop(self, *, interrupt=False):
        self.stop_requested = True
        self.state = 'stopping'
        self.finish(exit_code=130 if interrupt else 0)

    def stats(self):
        return {'state': self.state, 'session_id': self.session_id,
                'sources': {'loopback': {'connected': self.loopback_connected and not self.finished},
                             'mic': {'connected': self.mic_connected and not self.finished,
                                     'reconnects': self.mic_reconnects,
                                     'stopped': self.mic_uplink_stopped,
                                    'capture': {'state': self.mic_state,
                                                'in_meeting': self.in_meeting}}}}


if __name__ == '__main__':
    unittest.main()
