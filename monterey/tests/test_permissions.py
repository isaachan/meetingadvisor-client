import ctypes
from pathlib import Path
import unittest
from unittest.mock import Mock

from monterey_client.permissions import MicrophonePermission


class MicrophonePermissionTests(unittest.TestCase):
    def test_native_states_and_request_without_opening_an_audio_stream(self):
        api = Mock()
        permission = MicrophonePermission(loader=lambda: api)
        for raw, expected in [(0, 'not_determined'), (1, 'restricted'),
                              (2, 'denied'), (3, 'granted'), (99, 'unavailable')]:
            api.monterey_microphone_status.return_value = raw
            self.assertEqual(permission.status(), expected)
            self.assertEqual(permission.request(), expected)
        api.monterey_microphone_request.assert_called_once_with()

    def test_unavailable_library_fails_closed(self):
        permission = MicrophonePermission(loader=Mock(side_effect=OSError('not installed')))
        self.assertEqual(permission.status(), 'unavailable')
        self.assertEqual(permission.request(), 'unavailable')

    def test_native_library_loads_in_this_process_and_only_queries_status(self):
        library = Path(__file__).resolve().parents[1] / 'build/helpers/libmonterey_permissions.dylib'
        if not library.exists():
            self.skipTest('compile native components first')
        permission = MicrophonePermission(loader=lambda: ctypes.CDLL(str(library)))
        self.assertIn(permission.status(), ['not_determined', 'restricted', 'denied', 'granted'])
