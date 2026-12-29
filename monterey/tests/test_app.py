import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication
from gui import config
from gui.app import MainWindow, Controller
from gui.update import KIND_FORCED

from fixtures import inventory, settings
from monterey_client.app import (HealthGatedDetector, ManualUpdater, MontereyController,
                                 MontereyWindow, MontereyCaptureJob)
from monterey_client.paths import BUNDLE_ID, data_root
from monterey_client.startup import set_enabled


class IsolationTests(unittest.TestCase):
    def test_runtime_data_and_launchagent_are_separate(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(data_root().name, 'gui-monterey')
        with tempfile.TemporaryDirectory() as temp:
            executable = Path(temp) / 'MeetingAdvisorMonterey.app/Contents/MacOS/MeetingAdvisorMonterey'
            executable.parent.mkdir(parents=True)
            standard = Path(temp) / 'Library/LaunchAgents/com.meetingadvisor.gui.plist'
            standard.parent.mkdir(parents=True)
            standard.write_bytes(b'unchanged')
            set_enabled(True, executable=executable, home=temp, frozen=True)
            self.assertTrue((standard.parent / f'{BUNDLE_ID}.plist').exists())
            set_enabled(False, executable=executable, home=temp, frozen=True)
            self.assertEqual(standard.read_bytes(), b'unchanged')

    def test_updater_never_fetches_or_installs_standard_manifest(self):
        updater = ManualUpdater(config.MemoryConfigStore())
        with patch('gui.update_client.fetch_manifest', side_effect=AssertionError('network')):
            self.assertEqual(updater.check_now(), {'kind': 'none'})
            self.assertEqual(updater.note_server_min_supported('99.0.0')['kind'], KIND_FORCED)
        with self.assertRaises(RuntimeError):
            updater.download_now({'asset': {'url': 'https://example.com/standard.zip'}})
        with self.assertRaises(RuntimeError):
            updater.commit()

    def test_route_failure_closes_the_microphone_gate(self):
        with patch('monterey_client.app.helper_path', return_value=Path('/fake/helper')):
            loopback = Mock()
            detector = HealthGatedDetector(loopback)
        detector.apply(False, 'meeting_state', 'unmuted', True)
        detector.apply(False, 'meeting_state', 'unmuted', True)
        loopback.stats.return_value = {'state': 'open'}
        self.assertTrue(detector.get_state()['known'])
        loopback.stats.return_value = {'state': 'error'}
        state = detector.get_state()
        self.assertFalse(state['known'])
        self.assertIsNone(state['muted'])

    def test_device_failure_cannot_show_a_healthy_network_as_green(self):
        job = MontereyCaptureJob({'session': 's', 'event': 'e', 'url': 'ws://example',
                                  'token': 'test'}, out_root='/unused')
        snapshot = {'sources': {
            'loopback': {'connected': True, 'capture': {'state': 'error', 'detail': 'unplugged'}},
            'mic': {'connected': True, 'capture': {'state': 'unknown'}},
        }}
        with patch('gui.capture.CaptureJob.stats', return_value=snapshot):
            result = job.stats()
        self.assertFalse(result['sources']['loopback']['connected'])
        self.assertEqual(result['sources']['mic']['capture']['state'], 'error')


class UIAndControllerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.store = config.MemoryConfigStore()
        self.store.values.update(settings())
        self.microphone = Mock()
        self.microphone.status.return_value = 'granted'
        self.microphone.request.return_value = 'granted'
        self.controller = MontereyController(self.store, inventory=lambda **_kw: inventory(),
                                             microphone=self.microphone)
        self.controller.run_async = lambda _work: None
        self.window = MontereyWindow(self.controller)
        self.addCleanup(self.cleanup_window)

    def cleanup_window(self):
        self.window._prepare_exit()
        self.window.preparation._permission_timer.stop()
        for timer in [self.window._login_timer, self.window._session_timer,
                      self.window._stats_timer, self.window._presence_timer,
                      self.window._quit_timer,
                      self.window._update_timer, self.window.tray._retry_timer]:
            timer.stop()
        self.app.removeEventFilter(self.window)
        self.window.tray.tray.hide()
        self.window.close()

    def test_shared_controller_and_window_are_reused(self):
        self.assertIsInstance(self.controller, Controller)
        self.assertIsInstance(self.window, MainWindow)
        self.assertEqual(self.window.windowTitle(), '会参谋 · Monterey')
        self.assertFalse(self.window._update_timer.isActive())

    def test_login_and_session_discovery_keep_shared_protocol(self):
        client = Mock()
        client.login_start.return_value = {'device_code': 'test-code',
                                          'login_url': 'https://example.com/login', 'expires_at': 999999}
        client.login_poll.return_value = {'status': 'completed', 'device_token': 'dt-test'}
        client.sessions.return_value = {'user': {'open_id': 'ou-test'}, 'sessions': []}
        self.controller.client_factory = lambda: client
        self.controller.do_boot()
        self.assertEqual(self.controller.state, 'login')
        self.controller.do_login_tick()
        self.assertEqual(self.controller.state, 'listing')
        self.assertEqual(self.store.get(config.KEY_DEVICE_TOKEN), 'dt-test')
        self.assertEqual(self.controller.do_poll_sessions()['sessions'], [])
        client.sessions.assert_called_once_with('dt-test')

    def test_setup_saves_only_a_valid_confirmed_route(self):
        dialog = self.window.preparation
        dialog._loaded(inventory())
        dialog.confirmed.setChecked(False)
        self.store.set('monterey_route_confirmed', 'false')
        dialog.accept_selection()
        self.assertEqual(self.store.get('monterey_route_confirmed'), 'false')
        dialog.confirmed.setChecked(True)
        dialog.accept_selection()
        self.assertEqual(self.store.get('monterey_route_confirmed'), 'true')

    def test_unprepared_capture_never_creates_a_job(self):
        self.store.set('monterey_route_confirmed', 'false')
        self.controller.job_factory = Mock(side_effect=AssertionError('must not create job'))
        errors = []
        self.controller.capture_finished.connect(errors.append)
        with patch.object(self.window, '_open_preparation'):
            self.controller.do_start_capture({'phase': 'running', 'recorder_command_args': {'session': 's'}})
        self.assertIsNone(self.controller.job)
        self.assertIn('确认音频路由', errors[0]['error'])

    def test_preparation_activation_brings_window_forward(self):
        with patch('gui.app.QApplication.platformName', return_value='cocoa'), \
                patch('gui.app.platforms.activate_application') as activate, \
                patch.object(self.window.preparation, 'inspect'):
            self.window._open_preparation()
        activate.assert_called_once_with()
        self.window.preparation.hide()

    def test_pending_microphone_request_updates_asynchronously_and_blocks_finish(self):
        dialog = self.window.preparation
        self.microphone.status.return_value = 'not_determined'
        self.microphone.request.return_value = 'not_determined'
        dialog._loaded(inventory())
        self.assertIn('尚未请求', dialog.status.text())
        self.assertFalse(dialog.save.isEnabled())
        # The worker is not needed to simulate the separately arriving TCC reply.
        with patch('monterey_client.preparation.threading.Thread'):
            dialog.inspect(request_permissions=True)
        self.microphone.request.assert_called_once()
        dialog._loaded(inventory())
        self.assertTrue(dialog._permission_timer.isActive())
        self.assertIn('等待系统授权', dialog.status.text())
        self.assertFalse(dialog.permissions.isEnabled())
        self.microphone.status.return_value = 'granted'
        dialog._poll_microphone()
        self.assertFalse(dialog._permission_timer.isActive())
        self.assertTrue(dialog.save.isEnabled())
        self.assertTrue(dialog.permissions.isEnabled())
        self.assertIn('麦克风：已授权', dialog.status.text())

    def test_denied_and_revoked_permissions_cannot_save_preparation(self):
        dialog = self.window.preparation
        for state in ['denied', 'restricted', 'unavailable']:
            with self.subTest(state=state):
                self.microphone.status.return_value = state
                dialog._loaded(inventory())
                dialog.confirmed.setChecked(True)
                self.store.set('monterey_route_confirmed', 'false')
                dialog.accept_selection()
                self.assertFalse(dialog.save.isEnabled())
                self.assertEqual(self.store.get('monterey_route_confirmed'), 'false')
                self.assertIn('麦克风', dialog.status.text())
        self.microphone.status.return_value = 'granted'
        dialog._loaded(inventory())
        dialog.confirmed.setChecked(True)
        self.microphone.status.return_value = 'denied'
        dialog.accept_selection()
        self.assertEqual(self.store.get('monterey_route_confirmed'), 'false')

    def test_setting_autostart_does_not_call_standard_registration(self):
        self.controller.do_save_server = Mock()
        with patch('monterey_client.startup.set_enabled') as legacy, \
                patch('gui.autostart.set_enabled', side_effect=AssertionError('standard registration')):
            self.window._save_server(True, True)
        legacy.assert_called_once_with(True)

    def test_server_upgrade_requirement_is_preserved_without_standard_download(self):
        self.controller.enter_update_required({'min_supported': '99.0.0'})
        self.assertEqual(self.controller.state, 'update_required')
        self.assertIsNotNone(self.window._required_notice)
        self.assertIsNone(self.window.updater._installer)
