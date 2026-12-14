import unittest

from fixtures import inventory, settings
from monterey_client.devices import PreparationError, validate_route


class DeviceTests(unittest.TestCase):
    def test_valid_isolated_route(self):
        route = validate_route(inventory(), settings())
        self.assertEqual(route.virtual['uid'], 'blackhole')
        self.assertEqual(route.microphone['uid'], 'mic')

    def test_system_wide_capture_is_rejected(self):
        for key in ['default_output', 'system_output']:
            for uid in ['multi', 'blackhole']:
                with self.subTest(key=key, uid=uid):
                    snapshot = inventory()
                    snapshot[key] = uid
                    with self.assertRaisesRegex(PreparationError, '仅在飞书'):
                        validate_route(snapshot, settings())

    def test_missing_or_disconnected_playback_is_rejected(self):
        for change in ['missing-virtual', 'disconnected-speakers', 'no-speaker-in-multi']:
            with self.subTest(change=change):
                snapshot = inventory()
                if change == 'missing-virtual':
                    snapshot['devices'][0]['alive'] = False
                elif change == 'disconnected-speakers':
                    snapshot['devices'][1]['alive'] = False
                else:
                    snapshot['devices'][3]['subdevices'] = ['blackhole']
                with self.assertRaises(PreparationError):
                    validate_route(snapshot, settings())

    def test_virtual_microphone_cannot_duplicate_remote_audio(self):
        snapshot = inventory()
        snapshot['default_input'] = 'blackhole'
        with self.assertRaisesRegex(PreparationError, '真实麦克风'):
            validate_route(snapshot, settings())

    def test_confirmation_and_both_permissions_are_required(self):
        for key in ['confirmation', 'screen', 'accessibility']:
            with self.subTest(key=key):
                snapshot, chosen = inventory(), settings()
                if key == 'confirmation':
                    chosen['monterey_route_confirmed'] = 'false'
                else:
                    snapshot['permissions'][key] = False
                with self.assertRaises(PreparationError):
                    validate_route(snapshot, chosen)

    def test_microphone_permission_is_required_before_opening_any_audio_input(self):
        for state in [None, 'not_determined', 'denied', 'restricted', 'unavailable']:
            with self.subTest(state=state):
                snapshot = inventory()
                snapshot['permissions']['microphone'] = state
                with self.assertRaisesRegex(PreparationError, '麦克风尚未授权'):
                    validate_route(snapshot, settings())
