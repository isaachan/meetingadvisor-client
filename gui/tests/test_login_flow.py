"""LoginFlow state machine with a scripted fake client."""
import unittest

from gui.api import ApiError, NetworkError
from gui.login import LoginFlow


class FakeClient:
    def __init__(self):
        self.poll_results = []
        self.replace_results = []
        self.start_result = {'login_url': 'https://accounts.feishu.cn/x',
                             'device_code': 'dc-1', 'expires_at': 1.0}

    def login_start(self, device_name):
        self.device_name = device_name
        return dict(self.start_result)

    def login_replace(self, device_code):
        self.replace_codes = getattr(self, 'replace_codes', []) + [device_code]
        result = self.replace_results.pop(0)
        if isinstance(result, Exception):
            raise result
        return dict(result)

    def login_poll(self, device_code):
        result = self.poll_results.pop(0)
        if isinstance(result, Exception):
            raise result
        return dict(result)


class LoginFlowTests(unittest.TestCase):
    def test_pending_then_completed(self):
        client = FakeClient()
        client.poll_results = [{'status': 'pending'},
                               {'status': 'pending'},
                               {'status': 'completed', 'device_token': 'dt-9',
                                'user': {'open_id': 'ou_A', 'name': 'K'}}]
        flow = LoginFlow(client)
        start = flow.begin()
        self.assertEqual(start['device_code'], 'dc-1')
        self.assertTrue(flow.in_progress)
        self.assertEqual(flow.tick()['state'], 'awaiting_scan')
        self.assertEqual(flow.tick()['state'], 'awaiting_scan')
        done = flow.tick()
        self.assertEqual(done, {'state': 'completed', 'device_token': 'dt-9',
                                'user': {'open_id': 'ou_A', 'name': 'K'}})
        self.assertFalse(flow.in_progress)

    def test_expired_is_terminal_and_restarts_on_begin(self):
        client = FakeClient()
        client.poll_results = [ApiError(410, 'expired', 'x')]
        flow = LoginFlow(client)
        flow.begin()
        self.assertEqual(flow.tick()['state'], 'expired')
        self.assertFalse(flow.in_progress)
        client.poll_results = [{'status': 'pending'}]
        flow.begin()
        self.assertEqual(flow.tick()['state'], 'awaiting_scan')
    def test_consumed_device_code_maps_to_expired(self):
        client = FakeClient()
        client.poll_results = [ApiError(404, 'unknown_device', 'x')]
        flow = LoginFlow(client)
        flow.begin()
        self.assertEqual(flow.tick()['state'], 'expired')

    def test_upgrade_required_is_terminal(self):
        client = FakeClient()
        client.poll_results = [
            ApiError(426, 'upgrade_required', 'x', min_supported='0.1.6')]
        flow = LoginFlow(client)
        flow.begin()
        self.assertEqual(flow.tick(),
                         {'state': 'upgrade_required', 'min_supported': '0.1.6'})
        self.assertFalse(flow.in_progress)

    def test_network_and_auth_unavailable_are_transient(self):
        client = FakeClient()
        client.poll_results = [NetworkError('down'),
                               ApiError(409, 'auth_unavailable', 'x'),
                               {'status': 'pending'}]
        flow = LoginFlow(client)
        flow.begin()
        self.assertEqual(flow.tick()['state'], 'unavailable')
        self.assertEqual(flow.tick()['state'], 'unavailable')
        self.assertTrue(flow.in_progress)
        self.assertEqual(flow.tick()['state'], 'awaiting_scan')

    def test_completed_without_token_is_expired(self):
        client = FakeClient()
        client.poll_results = [{'status': 'completed'}]
        flow = LoginFlow(client)
        flow.begin()
        self.assertEqual(flow.tick()['state'], 'expired')

    def test_begin_sends_host_device_name(self):
        from gui.login import MAX_DEVICE_NAME_LENGTH, default_device_name
        name = default_device_name()
        self.assertTrue(1 <= len(name) <= MAX_DEVICE_NAME_LENGTH)
        client = FakeClient()
        flow = LoginFlow(client)
        flow.begin()
        self.assertEqual(client.device_name, name)
        with self.subTest(name='explicit'):
            flow = LoginFlow(client, device_name='Kai-MacBook-Pro')
            flow.begin()
            self.assertEqual(client.device_name, 'Kai-MacBook-Pro')

    def test_binding_conflict_pauses_polling_and_replace_completes(self):
        from gui.api import ApiError
        client = FakeClient()
        client.poll_results = [{'status': 'binding_conflict',
                                'bound_device': {'name': 'Old-Mac',
                                                 'bound_at': 1766380000}}]
        flow = LoginFlow(client)
        flow.begin()
        conflict = flow.tick()
        self.assertEqual(conflict['state'], 'binding_conflict')
        self.assertEqual(conflict['bound_device']['name'], 'Old-Mac')
        self.assertTrue(flow.awaiting_action)
        # Paused polling must not consume another server poll.
        self.assertEqual(flow.tick()['state'], 'binding_conflict')
        client.replace_results = [{'status': 'completed', 'device_token': 'dt-new',
                                   'user': {'open_id': 'ou_A'}}]
        done = flow.replace()
        self.assertEqual(done['state'], 'completed')
        self.assertEqual(done['device_token'], 'dt-new')
        self.assertEqual(client.replace_codes, ['dc-1'])
        self.assertFalse(flow.in_progress)

    def test_binding_conflict_null_name_and_replace_failure_retry(self):
        client = FakeClient()
        client.poll_results = [{'status': 'binding_conflict', 'bound_device': {}}]
        flow = LoginFlow(client)
        flow.begin()
        self.assertIsNone(flow.tick()['bound_device']['name'])
        client.replace_results = [NetworkError('down'), ApiError(503, 'internal', 'x'),
                                  {'status': 'completed', 'device_token': 'dt-2'}]
        for _ in range(2):
            self.assertEqual(flow.replace()['state'], 'replace_failed')
            self.assertTrue(flow.awaiting_action)
        self.assertEqual(flow.replace()['state'], 'completed')
        self.assertEqual(len(client.replace_codes), 3)

    def test_cancel_keeps_empty_and_stops_polling(self):
        client = FakeClient()
        client.poll_results = [{'status': 'binding_conflict', 'bound_device': {'name': None}}]
        flow = LoginFlow(client)
        flow.begin()
        flow.tick()
        flow.cancel()
        self.assertFalse(flow.in_progress)
        self.assertFalse(flow.awaiting_action)

    def test_tick_without_begin_raises(self):
        with self.assertRaises(RuntimeError):
            LoginFlow(FakeClient()).tick()


if __name__ == '__main__':
    unittest.main()
