"""Session snapshot normalization."""
import unittest

from gui.api import NetworkError
from gui.sessions import normalize_sessions


class NormalizeTests(unittest.TestCase):
    def test_waiting_session_is_preserved_without_capture_args(self):
        session = {'session_id': 's-waiting', 'phase': 'waiting',
                   'title': '周会', 'meeting_no': '123',
                   'recorder_command_args': None}
        snapshot = normalize_sessions({'user': {'open_id': 'ou_A'},
                                       'sessions': [session]})
        self.assertEqual(len(snapshot['sessions']), 1)
        self.assertEqual(snapshot['sessions'][0], {**session, 'started_at': None, 'activation': 'manual', 'vc_meeting_id': None})

    def test_happy_path(self):
        payload = {'user': {'open_id': 'ou_A', 'name': 'Kai Han',
                            'email': 'k@nio.com'},
                   'sessions': [
                       {'session_id': 's-2', 'meeting_no': '222', 'title': 'B',
                        'phase': 'draining', 'started_at': 2.0,
                        'recorder_command_args': None},
                       {'session_id': 's-1', 'meeting_no': '111', 'title': 'A',
                         'phase': 'running', 'started_at': 1.0,
                        'recorder_command_args': {'session': 's-1', 'event': 'c/e',
                                                  'url': 'ws://h:8400/ingest',
                                                  'token': 'st-x', 'mic': False}}]}
        snapshot = normalize_sessions(payload)
        self.assertEqual(snapshot['user']['open_id'], 'ou_A')
        self.assertEqual([s['session_id'] for s in snapshot['sessions']],
                         ['s-2', 's-1'])
        self.assertEqual(snapshot['sessions'][0]['recorder_command_args'], None)
        self.assertEqual(snapshot['sessions'][1]['recorder_command_args']['token'],
                         'st-x')

    def test_malformed_items_are_dropped(self):
        payload = {'user': {'open_id': 'ou_A'}, 'sessions': [
            {'session_id': 's-ok', 'phase': 'running',
              'recorder_command_args': None},
            {'session_id': 's-paused', 'phase': 'paused',
             'recorder_command_args': None},
            {'session_id': 's-bad-phase', 'phase': 'ended'},
            {'session_id': '', 'phase': 'running'},
            'garbage',
            {'session_id': 's-bad-args', 'phase': 'running',
             'recorder_command_args': {'session': 's-bad-args'}}]}
        snapshot = normalize_sessions(payload)
        self.assertEqual([s['session_id'] for s in snapshot['sessions']],
                         ['s-ok', 's-paused'])

    def test_vc_meeting_id_preserves_string_and_rejects_other_shapes(self):
        payload = {'user': {'open_id': 'ou_A'}, 'sessions': [
            {'session_id': 's-1', 'phase': 'running',
             'vc_meeting_id': '7723756209014131695',
             'recorder_command_args': None},
            {'session_id': 's-2', 'phase': 'running', 'vc_meeting_id': 123,
             'recorder_command_args': None},
            {'session_id': 's-3', 'phase': 'running', 'vc_meeting_id': '12a',
             'recorder_command_args': None},
        ]}
        sessions = normalize_sessions(payload)['sessions']
        self.assertEqual(sessions[0]['vc_meeting_id'], '7723756209014131695')
        self.assertIsNone(sessions[1]['vc_meeting_id'])
        self.assertIsNone(sessions[2]['vc_meeting_id'])

    def test_missing_user_or_sessions_raises(self):
        with self.assertRaises(NetworkError):
            normalize_sessions({'sessions': []})
        with self.assertRaises(NetworkError):
            normalize_sessions({'user': {'open_id': 'ou_A'}})
        with self.assertRaises(NetworkError):
            normalize_sessions('nope')


if __name__ == '__main__':
    unittest.main()
