import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from gui import config
from gui.auto_online import AutoReconnect
from gui.local_meeting import LocalMeetingPresence
from gui.sessions import normalize_sessions
from test_app_smoke import PYSIDE_READY, FakeJob, ScriptedClient

if PYSIDE_READY:
    from PySide6.QtWidgets import QApplication
    from gui.app import Controller


class AutomaticPolicyTests(unittest.TestCase):
    def test_backoff_caps_and_resets_for_a_new_session(self):
        now = 100
        policy = AutoReconnect(clock=lambda: now)
        self.assertTrue(policy.ready('s-1'))
        for delay in (2, 4, 8, 16, 32, 60, 60):
            policy.attempted()
            self.assertFalse(policy.ready('s-1'))
            now += delay
            self.assertTrue(policy.ready('s-1'))
        policy.attempted()
        self.assertTrue(policy.ready('s-2'))

    def test_presence_waits_for_review_and_reports_absent_evidence(self):
        class Watcher:
            state = {'state': 'joined', 'meeting_id': '772', 'reason': 'joined'}
            def refresh(self):
                return dict(self.state)
        watcher = Watcher()
        now = [10.0]
        presence = LocalMeetingPresence(
            review_seconds=3.0, clock=lambda: now[0],
            watcher_factory=lambda: watcher)
        self.assertEqual(presence.snapshot()['state'], 'unknown')
        presence.poll_once()
        self.assertEqual(presence.snapshot()['state'], 'unknown')
        now[0] += 3.0
        presence.poll_once()
        self.assertEqual(presence.snapshot()['state'], 'joined')
        watcher.state = {'state': 'unknown', 'meeting_id': None,
                         'reason': 'layer_mismatch'}
        presence.poll_once()
        self.assertEqual(presence.snapshot()['state'], 'unknown')
        presence.start()
        presence.stop()

    def test_activation_survives_normalization(self):
        payload = ScriptedClient().sessions_payload
        payload['sessions'][0]['activation'] = 'auto'
        self.assertEqual(normalize_sessions(payload)['sessions'][0]['activation'], 'auto')


@unittest.skipUnless(PYSIDE_READY, 'PySide6 not installed')
class AutomaticControllerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.store = config.MemoryConfigStore()
        config.save_device_token(self.store, 'device')
        config.save_auto_connect(self.store, True)
        self.client = ScriptedClient()
        self.client.sessions_payload['sessions'][0]['activation'] = 'auto'
        self.in_meeting = True
        self.now = 100
        self.controller = Controller(self.store, client_factory=lambda: self.client,
            job_factory=lambda args, out_root: FakeJob(args),
            local_presence=lambda: self.in_meeting)
        self.controller.auto_reconnect = AutoReconnect(clock=lambda: self.now)
        self.controller.token = 'device'
        self.controller.state = 'listing'
        self.notices = []
        self.controller.auto_online_started.connect(self.notices.append)

    def test_reconnects_after_completion_and_notifies_once(self):
        self.controller.do_poll_sessions()
        first = self.controller.job
        self.assertIsNotNone(first)
        first.finish(exit_code=3)
        self.controller.poll_capture_stats()
        self.controller.do_poll_sessions()
        self.assertIsNone(self.controller.job)
        self.now += 3
        self.controller.do_poll_sessions()
        self.assertIsNotNone(self.controller.job)
        self.assertIsNot(self.controller.job, first)
        self.assertEqual(len(self.notices), 1)

    def test_user_stop_survives_restart_and_only_blocks_current_session(self):
        self.controller.do_poll_sessions()
        first = self.controller.job
        self.controller.do_user_disconnect()
        self.assertTrue(first.stop_requested)
        self.controller.poll_capture_stats()
        self.now += 120
        self.controller.do_poll_sessions()
        self.assertIsNone(self.controller.job)
        restarted = Controller(self.store, client_factory=lambda: self.client,
                               job_factory=lambda args, out_root: FakeJob(args),
                               local_presence=lambda: True)
        restarted.do_boot()
        session = self.client.sessions_payload['sessions'][0]
        for phase in ('running', 'paused', 'running'):
            session['phase'] = phase
            restarted.do_poll_sessions()
            self.assertIsNone(restarted.job)
        session['session_id'] = session['recorder_command_args']['session'] = 's-2'
        restarted.do_poll_sessions(connect_id='s-1')
        self.assertIsNone(restarted.job)
        restarted.do_poll_sessions()
        self.assertEqual(restarted.job.session_id, 's-2')

    def test_paused_then_running_can_automatically_reconnect(self):
        self.controller.do_poll_sessions()
        job = self.controller.job
        self.client.sessions_payload['sessions'][0]['phase'] = 'paused'
        self.controller.do_poll_sessions()
        self.assertTrue(job.stop_requested)
        job.finish()
        self.controller.poll_capture_stats()
        self.client.sessions_payload['sessions'][0]['phase'] = 'running'
        self.now += 10
        self.controller.do_poll_sessions()
        self.assertIsNotNone(self.controller.job)

    def test_settings_close_restores_auto_online(self):
        self.controller.do_edit_server()
        self.assertEqual(self.controller.state, 'settings')
        self.controller.do_poll_sessions()
        self.assertIsNone(self.controller.job)
        self.controller.do_close_settings()
        self.assertEqual(self.controller.state, 'listing')
        self.controller.do_poll_sessions()
        self.assertIsNotNone(self.controller.job)

    def test_local_absence_and_disabled_preference_prevent_automatic_capture(self):
        self.in_meeting = False
        self.controller.do_poll_sessions()
        self.assertIsNone(self.controller.job)
        self.in_meeting = True
        config.save_auto_connect(self.store, False)
        self.controller.do_poll_sessions()
        self.assertIsNone(self.controller.job)

    def test_capture_keeps_presence_running_until_explicit_stop(self):
        class Presence:
            started = stopped = 0
            def start(self): self.started += 1
            def stop(self): self.stopped += 1
            def snapshot(self):
                return {'state': 'joined', 'meeting_id': '7723756209014131695', 'reason': 'test'}
        presence = Presence()
        controller = Controller(self.store, client_factory=lambda: self.client,
            job_factory=lambda args, out_root: FakeJob(args), local_presence=presence)
        controller.auto_reconnect = AutoReconnect(clock=lambda: self.now)
        controller.token = 'device'
        controller.state = 'listing'
        controller._connect()
        controller._start_local_presence()
        controller.do_presence_tick()
        controller.do_poll_sessions()
        self.assertIsNotNone(controller.job)
        self.assertEqual((presence.started, presence.stopped), (1, 0))
        first = controller.job
        first.finish(exit_code=3)
        controller.poll_capture_stats()
        self.now += 3
        controller.do_poll_sessions()
        self.assertIsNotNone(controller.job)
        self.assertIsNot(controller.job, first)
        self.assertEqual((presence.started, presence.stopped), (1, 0))
        controller.stop_presence()
        self.assertEqual(presence.stopped, 1)
