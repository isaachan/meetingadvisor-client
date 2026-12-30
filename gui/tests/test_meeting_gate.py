"""Local meeting identity and confirmed presence gate capture."""
import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from gui import config
from gui.api import NetworkError
from gui.auto_online import AutoReconnect
from gui.presence import PresenceReporter

try:
    import PySide6  # noqa: F401
    from PySide6.QtWidgets import QApplication
    PYSIDE_READY = True
except ImportError:
    PYSIDE_READY = False

ROOM = '7723756209014131695'
OTHER = '7723756209014131696'


@unittest.skipUnless(PYSIDE_READY, 'PySide6 not installed')
class MeetingGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from test_app_smoke import FakeJob, ScriptedClient
        from gui.app import Controller
        self.client = ScriptedClient()
        self.client.sessions_payload['sessions'][0]['activation'] = 'auto'
        self.client.sessions_payload['sessions'][0]['vc_meeting_id'] = ROOM
        self.store = config.MemoryConfigStore()
        config.save_device_token(self.store, 'dt-x')
        config.save_auto_connect(self.store, True)

        class LocalPresence:
            def __init__(self):
                self.value = {'state': 'unknown', 'meeting_id': None,
                              'reason': 'log_missing'}
            def start(self): pass
            def stop(self): pass
            def snapshot(self): return dict(self.value)
        self.local = LocalPresence()
        self.now = [100.0]
        self.reporter = PresenceReporter(clock=lambda: self.now[0])
        self.controller = Controller(
            self.store, client_factory=lambda: self.client,
            job_factory=lambda args, out_root: FakeJob(args),
            local_presence=self.local, presence_reporter=self.reporter)
        self.controller.auto_reconnect = AutoReconnect(clock=lambda: self.now[0])
        self.notices = []
        self.controller.local_presence_notice.connect(self.notices.append)
        self.controller.do_boot()
        self.controller.state = 'listing'

    def set_local(self, state, meeting_id=None, reason='test', detail=None):
        self.local.value = {'state': state, 'meeting_id': meeting_id,
                            'reason': reason, 'detail': detail}
        self.controller._on_local_presence_change(dict(self.local.value))

    def confirm(self):
        self.controller.do_presence_tick()

    def session(self):
        return self.client.sessions_payload['sessions'][0]

    def test_capture_requires_local_match_and_confirmed_report(self):
        self.set_local('joined', ROOM)
        self.controller.do_poll_sessions()
        self.assertIsNone(self.controller.job)
        self.assertTrue(any('尚未同步' in item for item in self.notices))
        self.confirm()
        self.controller.do_poll_sessions()
        self.assertIsNotNone(self.controller.job)

    def test_reconnect_must_pass_presence_gate_before_resuming_automatic_attempts(self):
        self.set_local('joined', ROOM)
        self.confirm()
        self.controller.do_poll_sessions()
        self.controller.do_user_disconnect()
        self.controller.poll_capture_stats()
        self.set_local('joined', OTHER)
        self.confirm()
        self.controller.do_poll_sessions(connect_id='s-1')
        self.assertIsNone(self.controller.job)
        self.now[0] += 30
        self.set_local('joined', ROOM)
        self.confirm()
        self.controller.do_poll_sessions()
        self.assertIsNone(self.controller.job)
        self.controller.do_poll_sessions(connect_id='s-1')
        self.assertTrue(self.controller.capturing)
        self.controller.job.finish(exit_code=3)
        self.controller.poll_capture_stats()
        self.controller.do_poll_sessions()
        self.assertTrue(self.controller.capturing)

    def test_local_switch_or_leave_stops_capture_immediately(self):
        self.set_local('joined', ROOM)
        self.confirm()
        self.controller.do_poll_sessions()
        job = self.controller.job
        self.assertIsNotNone(job)
        self.set_local('joined', OTHER)
        self.assertTrue(job.stop_requested)
        job.finish()
        self.controller.poll_capture_stats()
        self.now[0] += 5
        self.set_local('joined', ROOM)
        self.confirm()
        self.controller.do_poll_sessions()
        job = self.controller.job
        self.assertIsNotNone(job)
        self.set_local('left', None, 'left')
        self.assertTrue(job.stop_requested)
        self.assertEqual(self.reporter.desired, ('left', None))

    def test_missing_vc_meeting_id_blocks_and_explains(self):
        self.session().pop('vc_meeting_id')
        self.set_local('joined', ROOM)
        self.confirm()
        self.controller.do_poll_sessions()
        self.assertIsNone(self.controller.job)
        self.assertTrue(any('缺少会议标识' in item for item in self.notices))
        self.assertIsNone(self.controller.do_start_capture(self.session()))

    def test_suspected_tail_gap_stops_capture_reports_unknown_then_recovers(self):
        self.set_local('joined', ROOM)
        self.confirm()
        self.controller.do_poll_sessions()
        job = self.controller.job
        self.assertIsNotNone(job)
        self.set_local('unknown', None, 'log_gap', 'rtc_suspect_tail')
        self.assertTrue(job.stop_requested)
        self.assertEqual(self.reporter.desired, ('unknown', None))
        self.assertEqual(self.controller.local_state['detail'], 'rtc_suspect_tail')
        self.assertEqual(self.controller.do_presence_tick()['confirmed'], ('unknown', None))
        job.finish()
        self.controller.poll_capture_stats()
        self.now[0] += 5
        self.set_local('joined', ROOM)
        self.confirm()
        self.controller.do_poll_sessions()
        self.assertIsNotNone(self.controller.job)
        self.assertFalse(self.controller.job.stop_requested)

    def gate_stops(self, captured):
        return [record.getMessage() for record in captured.records
                if 'local gate stop' in record.getMessage()]

    def test_gate_log_distinguishes_local_state_from_confirmation_expiry(self):
        self.set_local('joined', ROOM, 'joined')
        self.confirm()
        self.controller.do_poll_sessions()
        job = self.controller.job
        with self.assertLogs('gui.app', level='INFO') as captured:
            self.set_local('unknown', None, 'log_gap', 'rtc_suspect_tail')
            self.controller.do_presence_tick()
            self.controller.poll_capture_stats()
        stops = self.gate_stops(captured)
        self.assertEqual(len(stops), 1)
        self.assertIn('cause=local_state', stops[0])
        self.assertIn('state=unknown reason=log_gap detail=rtc_suspect_tail', stops[0])
        self.assertNotIn(ROOM, '\n'.join(stops))

        job.finish()
        self.controller.poll_capture_stats()
        self.now[0] += 5
        self.set_local('joined', ROOM, 'joined')
        self.confirm()
        self.controller.do_poll_sessions()
        self.assertFalse(self.controller.job.stop_requested)
        self.client.presence_error = NetworkError('down')
        self.now[0] += 16
        with self.assertLogs('gui.app', level='INFO') as captured:
            self.controller.do_presence_tick()
        stops = self.gate_stops(captured)
        self.assertEqual(len(stops), 1)
        self.assertIn('cause=unconfirmed', stops[0])
        self.assertIn('state=joined reason=joined detail=None', stops[0])
        self.assertIn('confirmed=joined', stops[0])
        self.assertNotIn('confirm_age_s=None', stops[0])
        self.assertNotIn(ROOM, '\n'.join(stops))

    def test_gate_logs_each_job_once_even_when_cause_changes(self):
        self.set_local('joined', ROOM)
        self.confirm()
        self.controller.do_poll_sessions()
        with self.assertLogs('gui.app', level='INFO') as captured:
            self.controller.capture_session = None
            self.controller.do_presence_tick()
            self.set_local('left', None, 'left')
            self.controller.poll_capture_stats()
        stops = self.gate_stops(captured)
        self.assertEqual(len(stops), 1)
        self.assertIn('cause=no_session', stops[0])

    def test_manual_start_capture_also_requires_local_gate(self):
        self.set_local('joined', OTHER)
        self.confirm()
        self.assertIsNone(self.controller.do_start_capture(self.session()))
        self.set_local('joined', ROOM)
        self.confirm()
        self.assertIsNotNone(self.controller.do_start_capture(self.session()))

    def test_stale_or_failed_presence_stops_active_capture(self):
        self.set_local('joined', ROOM)
        self.confirm()
        self.controller.do_poll_sessions()
        job = self.controller.job
        self.assertIsNotNone(job)
        self.client.presence_error = NetworkError('down')
        self.now[0] += 16
        result = self.controller.do_presence_tick()
        self.assertEqual(result['state'], 'failed')
        self.assertTrue(job.stop_requested)

    def test_presence_success_refresh_keeps_capture_running(self):
        self.set_local('joined', ROOM)
        self.confirm()
        self.controller.do_poll_sessions()
        job = self.controller.job
        self.now[0] += 5
        self.assertEqual(self.controller.do_presence_tick()['state'], 'sent')
        self.assertFalse(job.stop_requested)

    def test_paused_or_draining_stops_and_disabled_auto_does_not_reconnect(self):
        self.set_local('joined', ROOM)
        self.confirm()
        self.controller.do_poll_sessions()
        job = self.controller.job
        self.session()['phase'] = 'paused'
        self.controller.do_poll_sessions()
        self.assertTrue(job.stop_requested)
        job.finish()
        self.controller.poll_capture_stats()
        self.now[0] += 10
        self.session()['phase'] = 'running'
        self.confirm()
        self.controller.do_poll_sessions()
        self.assertIsNotNone(self.controller.job)
        current = self.controller.job
        self.session()['phase'] = 'draining'
        self.controller.do_poll_sessions()
        self.assertTrue(current.stop_requested)

    def test_left_does_not_reconnect_even_if_remote_session_stays_running(self):
        self.set_local('joined', ROOM)
        self.confirm()
        self.controller.do_poll_sessions()
        job = self.controller.job
        self.assertIsNotNone(job)
        self.set_local('left', None, 'left')
        self.assertTrue(job.stop_requested)
        job.finish()
        self.controller.poll_capture_stats()
        self.now[0] += 10
        self.confirm()
        self.controller.do_poll_sessions()
        self.assertIsNone(self.controller.job)
        self.assertIsNone(self.controller.do_start_capture(self.session()))

    def test_notice_explains_missing_local_candidate_and_clears_on_capture(self):
        self.set_local('unknown', None, 'layer_mismatch')
        self.controller.do_poll_sessions()
        self.assertIsNone(self.controller.job)
        self.assertIn('证据冲突', self.notices[-1])
        self.set_local('joined', ROOM)
        self.confirm()
        self.controller.do_poll_sessions()
        self.assertIsNotNone(self.controller.job)
        self.assertEqual(self.notices[-1], '')


if __name__ == '__main__':
    unittest.main()
