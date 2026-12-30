"""Presence reporter validation, serial heartbeats, retry and freshness."""
import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from gui import config
from gui.api import ApiError, NetworkError
from gui.presence import PresenceReporter

try:
    import PySide6  # noqa: F401
    from PySide6.QtWidgets import QApplication
    PYSIDE_READY = True
except ImportError:
    PYSIDE_READY = False


class FakePresenceClient:
    def __init__(self):
        self.calls = []
        self.failures = []
        self.result = {'ok': True}

    def presence(self, token, state, meeting_id):
        self.calls.append((token, state, meeting_id))
        if self.failures:
            failure = self.failures.pop(0)
            if failure is not None:
                raise failure
        if isinstance(self.result, Exception):
            raise self.result
        return dict(self.result)


class ReporterTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.client = FakePresenceClient()
        self.reporter = PresenceReporter(clock=lambda: self.now)

    def bind(self):
        self.reporter.set_transport(self.client, 'dt-1')

    def test_state_validation_preserves_meeting_id_string(self):
        self.assertEqual(self.reporter.update('joined', '7723756209014131695'),
                         ('joined', '7723756209014131695'))
        for bad in (None, 123, '12a', '1' * 65, ''):
            self.assertEqual(self.reporter.update('joined', bad),
                             ('unknown', None), bad)
        self.assertEqual(self.reporter.update('left', '123'), ('left', None))
        self.assertEqual(self.reporter.update('unknown', '123'),
                         ('unknown', None))
        self.assertEqual(self.reporter.update('bogus', '123'),
                         ('unknown', None))

    def test_change_sends_immediately_and_heartbeat_every_five_seconds(self):
        self.bind()
        self.reporter.update('joined', '7723756209014131695')
        result = self.reporter.tick()
        self.assertEqual(result['state'], 'sent')
        self.assertTrue(result['confirmed_changed'])
        self.assertEqual(self.client.calls, [
            ('dt-1', 'joined', '7723756209014131695')])
        self.assertIsNone(self.reporter.tick())
        self.now += 4.9
        self.assertIsNone(self.reporter.tick())
        self.now += 0.2
        beat = self.reporter.tick()
        self.assertEqual(beat['state'], 'sent')
        self.assertFalse(beat['confirmed_changed'])
        self.assertEqual(len(self.client.calls), 2)
        self.now += 1
        self.reporter.update('left', None)
        self.assertEqual(self.reporter.tick()['state'], 'sent')
        self.assertEqual(self.client.calls[-1], ('dt-1', 'left', None))

    def test_only_latest_state_is_sent_without_offline_backlog(self):
        self.bind()
        self.reporter.update('joined', '772')
        self.reporter.update('left', None)
        self.reporter.tick()
        self.assertEqual(self.client.calls, [('dt-1', 'left', None)])

    def test_serial_single_in_flight_reentrant_tick(self):
        self.bind()
        self.reporter.update('joined', '772')
        original = self.client.presence
        attempts = []

        def presence(token, state, meeting_id):
            attempts.append(self.reporter.tick())
            return original(token, state, meeting_id)
        self.client.presence = presence
        self.assertEqual(self.reporter.tick()['state'], 'sent')
        self.assertEqual(attempts, [None])

    def test_failure_backoff_then_recovery_and_freshness(self):
        self.bind()
        self.reporter.update('joined', '772')
        self.client.failures = [NetworkError('down')]
        self.assertEqual(self.reporter.tick()['state'], 'failed')
        self.assertFalse(self.reporter.is_confirmed('joined', '772'))
        self.assertIsNone(self.reporter.tick())
        self.now += 1.0
        self.assertEqual(self.reporter.tick()['state'], 'sent')
        self.assertTrue(self.reporter.is_confirmed('joined', '772'))
        self.now += 15.1
        self.assertFalse(self.reporter.is_confirmed('joined', '772'))
        self.assertEqual(self.reporter.tick()['state'], 'sent')
        self.assertTrue(self.reporter.is_confirmed('joined', '772'))
        self.now += 5
        self.assertEqual(self.reporter.tick()['state'], 'sent')

    def test_backoff_grows_and_bad_reply_is_failure(self):
        self.bind()
        self.reporter.update('left', None)
        self.client.failures = [NetworkError('down'), NetworkError('down')]
        self.assertEqual(self.reporter.tick()['state'], 'failed')
        self.now += 0.9
        self.assertIsNone(self.reporter.tick())
        self.now += 0.2
        self.assertEqual(self.reporter.tick()['state'], 'failed')
        self.now += 1.9
        self.assertIsNone(self.reporter.tick())
        self.now += 0.2
        self.client.result = {}
        self.assertEqual(self.reporter.tick()['state'], 'failed')
        self.client.result = {'ok': True}
        self.now += 4.0
        self.assertEqual(self.reporter.tick()['state'], 'sent')

    def test_bad_token_and_upgrade_required_events(self):
        self.bind()
        self.reporter.update('joined', '772')
        self.client.failures = [ApiError(401, 'bad_token', 'x')]
        self.assertEqual(self.reporter.tick(), {'state': 'bad_token'})
        self.client.failures = [ApiError(426, 'upgrade_required', 'x',
                                         min_supported='0.2.0')]
        self.now += 5
        self.assertEqual(self.reporter.tick(), {'state': 'upgrade_required',
                                                'min_supported': '0.2.0'})

    def test_clear_stops_sending_and_ignores_late_result(self):
        self.bind()
        self.reporter.update('joined', '772')
        self.reporter.clear()
        self.assertIsNone(self.reporter.tick())
        self.assertEqual(self.client.calls, [])

    def test_400_bad_message_is_retried_with_backoff(self):
        self.bind()
        self.reporter.update('joined', '772')
        self.client.failures = [ApiError(400, 'bad_message', 'x')]
        result = self.reporter.tick()
        self.assertEqual(result['state'], 'failed')
        self.assertEqual(result['code'], 'bad_message')
        self.assertIsNone(self.reporter.tick())


def parse_reports(records):
    parsed = []
    for record in records:
        words = record.getMessage().split()
        fields = dict(item.split('=', 1) for item in words if '=' in item)
        parsed.append((fields['result'], fields))
    return parsed


class ReporterDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.client = FakePresenceClient()
        self.reporter = PresenceReporter(clock=lambda: self.now)
        self.reporter.set_transport(self.client, 'dt-secret')

    def assert_sanitised(self, records):
        text = '\n'.join(record.getMessage() for record in records)
        self.assertNotIn('772', text)
        self.assertNotIn('dt-secret', text)

    def test_confirmation_change_logged_once_and_heartbeats_only_at_debug(self):
        self.reporter.update('joined', '772')
        with self.assertLogs('gui.presence', level='INFO') as captured:
            self.reporter.tick()
            self.now += 5
            self.reporter.tick()
            self.now += 5
            self.reporter.tick()
        self.assertEqual([item for item, _ in parse_reports(captured.records)],
                         ['sent'])
        self.assertIn('confirmed=joined', captured.records[0].getMessage())
        self.assert_sanitised(captured.records)
        with self.assertLogs('gui.presence', level='DEBUG') as debug:
            self.now += 5
            self.reporter.tick()
        self.assertIn('heartbeat=1', debug.records[0].getMessage())
        self.reporter.update('left', None)
        with self.assertLogs('gui.presence', level='INFO') as captured:
            self.reporter.tick()
        self.assertIn('confirmed=left', captured.records[0].getMessage())
        self.assert_sanitised(captured.records)

    def test_failures_log_code_and_backoff_without_exception_text(self):
        self.reporter.update('joined', '772')
        self.client.failures = [
            NetworkError('offline https://host/x?token=dt-secret for 772'),
            ApiError(400, 'bad_message', 'rejected dt-secret 772')]
        with self.assertLogs('gui.presence', level='INFO') as captured:
            self.reporter.tick()
            self.now += 1.0
            self.reporter.tick()
        reports = parse_reports(captured.records)
        self.assertEqual([(item, fields['code'], fields['status'], fields['failures'],
                           fields['retry_in_s']) for item, fields in reports],
                         [('failed', 'network', 'None', '1', '1.0'),
                          ('failed', 'bad_message', '400', '2', '2.0')])
        self.assertEqual([record.levelname for record in captured.records],
                         ['INFO', 'WARNING'])
        self.assert_sanitised(captured.records)
        self.assertEqual(self.reporter.diagnostics(),
                         {'confirmed': None, 'confirm_age_s': None,
                          'failures': 2, 'version': 2})

    def test_bad_token_and_upgrade_required_are_logged_without_identifiers(self):
        self.reporter.update('joined', '772')
        self.client.failures = [ApiError(401, 'bad_token', 'token dt-secret of 772')]
        with self.assertLogs('gui.presence', level='WARNING') as captured:
            self.assertEqual(self.reporter.tick(), {'state': 'bad_token'})
        self.assertIn('result=bad_token', captured.records[0].getMessage())
        self.assert_sanitised(captured.records)

    def test_diagnostics_report_confirmation_age_without_meeting_id(self):
        self.assertEqual(self.reporter.diagnostics(),
                         {'confirmed': None, 'confirm_age_s': None,
                          'failures': 0, 'version': 1})
        self.reporter.update('joined', '772')
        self.reporter.tick()
        self.assertEqual(self.reporter.diagnostics(),
                         {'confirmed': 'joined', 'confirm_age_s': 0.0,
                          'failures': 0, 'version': 2})
        self.now += 16.25
        self.assertEqual(self.reporter.diagnostics()['confirm_age_s'], 16.2)


@unittest.skipUnless(PYSIDE_READY, 'PySide6 not installed')
class ControllerPresenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from test_app_smoke import FakeJob, ScriptedClient
        from gui.app import Controller
        self.client = ScriptedClient()
        self.store = config.MemoryConfigStore()
        config.save_device_token(self.store, 'dt-x')

        class LocalPresence:
            def __init__(self):
                self.snapshot_value = {'state': 'joined', 'meeting_id': '772',
                                       'reason': 'joined'}
            def start(self): pass
            def stop(self): pass
            def snapshot(self): return dict(self.snapshot_value)
        self.local = LocalPresence()
        self.now = 100.0
        self.reporter = PresenceReporter(clock=lambda: self.now)
        self.controller = Controller(
            self.store, client_factory=lambda: self.client,
            job_factory=lambda args, out_root: FakeJob(args),
            local_presence=self.local, presence_reporter=self.reporter)
        self.controller.do_boot()

    def test_boot_reports_and_signal_only_on_confirmed_change(self):
        confirmed = []
        self.controller.presence_confirmed.connect(confirmed.append)
        result = self.controller.do_presence_tick()
        self.assertEqual(result['state'], 'sent')
        self.assertEqual(self.client.presence_calls[-1],
                         ('dt-x', 'joined', '772'))
        self.assertEqual(confirmed, [{'state': 'joined', 'meeting_id': '772'}])
        self.now += 5
        self.assertFalse(self.controller.do_presence_tick()['confirmed_changed'])
        self.assertEqual(len(confirmed), 1)

    def test_bad_token_returns_to_login_and_stops_reporting(self):
        self.controller.do_presence_tick()
        self.client.presence_error = ApiError(401, 'bad_token', 'x')
        self.now += 5
        result = self.controller.do_presence_tick()
        self.assertEqual(result['state'], 'bad_token')
        self.assertEqual(self.controller.state, 'login')
        self.assertIsNone(self.controller.token)
        self.assertIsNone(config.load_state(self.store)['device_token'])
        self.assertIsNone(self.controller.presence_reporter.confirmed)

    def test_upgrade_required_enters_update_state_and_stops_reporting(self):
        self.client.presence_error = ApiError(426, 'upgrade_required', 'x',
                                              min_supported='0.2.0')
        result = self.controller.do_presence_tick()
        self.assertEqual(result['state'], 'upgrade_required')
        self.assertEqual(self.controller.state, 'update_required')
        self.assertIsNone(self.controller.do_presence_tick())

    def test_logout_stops_reporting(self):
        self.controller.do_presence_tick()
        self.controller.do_logout()
        self.assertEqual(self.controller.state, 'login')
        self.assertIsNone(self.controller.presence_reporter.confirmed)
        self.assertIsNone(self.controller.do_presence_tick())


if __name__ == '__main__':
    unittest.main()
