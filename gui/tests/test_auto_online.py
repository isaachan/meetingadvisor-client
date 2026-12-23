import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from gui import config
from gui.auto_online import AutoReconnect, LocalMeetingPresence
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

    def test_presence_is_lazy_and_rejects_stale_or_absent_evidence(self):
        class Detector:
            state = {'in_meeting': True, 'source': 'AX'}
            started = stopped = False
            def start(self): self.started = True
            def stop(self): self.stopped = True
            def get_state(self): return self.state
        detector = Detector()
        presence = LocalMeetingPresence(detector_factory=lambda: detector)
        self.assertFalse(detector.started)
        self.assertTrue(presence())
        detector.state = {'in_meeting': True, 'source': 'stale'}
        self.assertFalse(presence())
        detector.state = {'in_meeting': False, 'source': 'AX'}
        self.assertFalse(presence())
        presence.stop()
        self.assertTrue(detector.stopped)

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

    def test_capture_releases_presence_detector_and_restarts_afterwards(self):
        class Detector:
            started = stopped = 0
            def start(self): self.started += 1
            def stop(self): self.stopped += 1
            def get_state(self): return {'in_meeting': True, 'source': 'AX'}
        detector = Detector()
        presence = LocalMeetingPresence(detector_factory=lambda: detector)
        controller = Controller(self.store, client_factory=lambda: self.client,
            job_factory=lambda args, out_root: FakeJob(args), local_presence=presence)
        controller.auto_reconnect = AutoReconnect(clock=lambda: self.now)
        controller.token = 'device'
        controller.state = 'listing'
        controller.do_poll_sessions()
        self.assertIsNotNone(controller.job)
        self.assertEqual((detector.started, detector.stopped), (1, 1))
        first = controller.job
        first.finish(exit_code=3)
        controller.poll_capture_stats()
        self.now += 3
        controller.do_poll_sessions()
        self.assertIsNotNone(controller.job)
        self.assertIsNot(controller.job, first)
        self.assertEqual((detector.started, detector.stopped), (2, 2))
