"""Desktop notification client state, cursor, dedupe and error handling."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

try:
    import PySide6  # noqa: F401
    from PySide6.QtWidgets import QApplication
    PYSIDE_READY = True
except ImportError:
    PYSIDE_READY = False

from gui import config as config_mod
from gui import notifications as notifications_mod
from gui.api import ApiError, NetworkError


class NotificationStoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / 'notifications.json'

    def event(self, event_id, **extra):
        event = {'id': event_id, 'kind': 'reply', 'category': 'reply',
                 'title': '周会', 'meeting_no': '111', 'text': '内容',
                 'created_at': 100.0, 'popup': True, 'cursor': event_id}
        event.update(extra)
        return notifications_mod.normalize_notification(event)

    def test_normalize_defaults_and_truncates(self):
        event = notifications_mod.normalize_notification({
            'id': 'n1', 'text': 'x' * 5000, 'title': None,
            'meeting_no': '123', 'popup': 1, 'created_at': 12})
        self.assertEqual(len(event['text']), notifications_mod.MAX_TEXT_LENGTH + 1)
        self.assertTrue(event['text'].endswith('…'))
        self.assertIsNone(event['title'])
        self.assertEqual(notifications_mod.notification_heading(event), '123')
        self.assertTrue(event['popup'])
        self.assertIsNone(notifications_mod.normalize_notification({}))

    def test_dedupe_persist_and_clear(self):
        store = notifications_mod.NotificationStore(self.path)
        self.assertTrue(store.add(self.event('n1', text='第一条')))
        self.assertFalse(store.add(self.event('n1', text='重复')))
        self.assertTrue(store.add(self.event('n2', text='第二条')))
        store.persist()
        self.assertEqual(json.loads(self.path.read_text()), {
            'seen': ['n1', 'n2']})
        restarted = notifications_mod.NotificationStore(self.path)
        self.assertTrue(restarted.is_seen('n1'))
        self.assertTrue(restarted.is_seen('n2'))
        restarted.clear()
        self.assertFalse(restarted.is_seen('n1'))
        empty = notifications_mod.NotificationStore(self.path)
        self.assertFalse(empty.is_seen('n1'))

    def test_persist_works_when_fchmod_is_unavailable(self):
        store = notifications_mod.NotificationStore(self.path)
        store.add(self.event('n1'))
        with patch.object(notifications_mod.os, 'fchmod', None, create=True):
            store.persist()
        self.assertEqual(json.loads(self.path.read_text()), {'seen': ['n1']})
        self.assertEqual(list(self.path.parent.glob(f'.{self.path.name}.*')), [])

    def test_persist_failure_cleans_temporary_file(self):
        store = notifications_mod.NotificationStore(self.path)
        store.add(self.event('n1'))
        with patch.object(notifications_mod.os, 'replace',
                          side_effect=OSError('busy')):
            store.persist()
        self.assertFalse(self.path.exists())
        self.assertEqual(list(self.path.parent.glob(f'.{self.path.name}.*')), [])

    def test_legacy_history_is_dropped_from_disk(self):
        self.path.write_text(json.dumps({
            'history': [{'id': 'old', 'text': '不该保留'}],
            'seen': ['old']}), encoding='utf-8')
        store = notifications_mod.NotificationStore(self.path)
        self.assertTrue(store.is_seen('old'))
        self.assertEqual(json.loads(self.path.read_text()), {'seen': ['old']})

    def test_seen_are_bounded(self):
        store = notifications_mod.NotificationStore(None)
        for index in range(notifications_mod.SEEN_LIMIT + 20):
            store.add(self.event(f'n{index}'))
        self.assertFalse(store.is_seen('n0'))
        self.assertTrue(store.is_seen(
            f'n{notifications_mod.SEEN_LIMIT + 19}'))

    def test_corrupt_state_file_is_ignored(self):
        self.path.write_text('{bad', encoding='utf-8')
        store = notifications_mod.NotificationStore(self.path)
        self.assertFalse(store.is_seen('n1'))
        self.assertTrue(store.add(self.event('n1')))


class ConfigNotificationTests(unittest.TestCase):
    def test_pause_default_cursor_roundtrip(self):
        store = config_mod.MemoryConfigStore()
        self.assertFalse(config_mod.notification_paused(store))
        config_mod.save_notification_paused(store, True)
        self.assertTrue(config_mod.notification_paused(store))
        self.assertIsNone(config_mod.notification_cursor(store))
        config_mod.save_notification_cursor(store, 'c1')
        self.assertEqual(config_mod.notification_cursor(store), 'c1')
        config_mod.clear_notification_cursor(store)
        self.assertIsNone(config_mod.notification_cursor(store))
        with self.assertRaises(ValueError):
            config_mod.save_notification_cursor(store, '')


if PYSIDE_READY:
    from gui.app import Controller


class FakeClient:
    def __init__(self):
        self.notifications_payloads = []
        self.notifications_errors = []
        self.notification_calls = []
        self.notification_error = None

    def notifications(self, token, *, after=None, limit=50):
        self.notification_calls.append((token, after, limit))
        if self.notification_error is not None:
            raise self.notification_error
        if self.notifications_errors:
            error = self.notifications_errors.pop(0)
            if error is not None:
                raise error
        if self.notifications_payloads:
            return self.notifications_payloads.pop(0)
        return {'notifications': [], 'next_cursor': after}

    def login_start(self, device_name):
        return {'login_url': 'https://accounts.feishu.cn/x',
                'device_code': 'dc-1', 'expires_at': 1.0}

    def logout(self, token):
        return {'ok': True}


@unittest.skipUnless(PYSIDE_READY, 'PySide6 not installed')
class NotificationControllerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.store = config_mod.MemoryConfigStore()
        self.client = FakeClient()
        self.root = Path(self.temporary.name) / 'notifications'
        self.controller = Controller(
            self.store, client_factory=lambda: self.client,
            notifications_root=self.root,
            capture_out_root=self.temporary.name,
            diagnostics_root=Path(self.temporary.name) / 'diag',
            log_dir=Path(self.temporary.name) / 'logs',
            local_presence=lambda: True)
        self.controller.token = 'dt-1'
        self.controller.client = self.client
        self.popped = []
        self.controller.notification_popup.connect(self.popped.append)
        self.controller.run_async = lambda work: None

    def event(self, event_id, **extra):
        event = {'id': event_id, 'kind': 'reply', 'category': 'reply',
                 'title': '周会', 'meeting_no': '111', 'text': f'文本 {event_id}',
                 'created_at': 100.0, 'popup': True, 'cursor': event_id}
        event.update(extra)
        return event

    def test_poll_persists_cursor_and_dedupes(self):
        self.client.notifications_payloads = [
            {'notifications': [self.event('n1'), self.event('n2', popup=False)],
             'next_cursor': 'c2'}]
        popped = self.controller.do_poll_notifications()
        self.assertEqual([item['id'] for item in popped], ['n1'])
        self.assertEqual([item['id'] for item in self.popped], ['n1'])
        self.assertEqual(config_mod.notification_cursor(self.store), 'c2')
        self.assertTrue(self.controller.notification_store.is_seen('n2'))
        self.assertEqual(self.client.notification_calls[-1],
                         ('dt-1', None, 50))
        # Restarted client with the same cursor does not re-popup n1.
        self.client.notifications_payloads = [
            {'notifications': [self.event('n1'), self.event('n3')],
             'next_cursor': 'c3'}]
        self.controller.do_poll_notifications()
        self.assertEqual(self.client.notification_calls[-1][1], 'c2')
        self.assertEqual([item['id'] for item in self.popped], ['n1', 'n3'])

    def test_full_page_continues_immediately(self):
        first = [self.event(f'n{i}') for i in range(50)]
        second = [self.event('n50')]
        self.client.notifications_payloads = [
            {'notifications': first, 'next_cursor': 'n49'},
            {'notifications': second, 'next_cursor': 'n50'}]
        popped = self.controller.do_poll_notifications()
        self.assertEqual(len(popped), 51)
        self.assertEqual(len(self.client.notification_calls), 2)
        self.assertEqual(self.client.notification_calls[1][1], 'n49')
        self.assertEqual(config_mod.notification_cursor(self.store), 'n50')

    def test_paused_switch_skips_popup_but_advances_cursor(self):
        config_mod.save_notification_paused(self.store, True)
        self.client.notifications_payloads = [
            {'notifications': [self.event('n1')], 'next_cursor': 'c1'}]
        self.controller.do_poll_notifications()
        self.assertEqual(self.popped, [])
        self.assertTrue(self.controller.notification_store.is_seen('n1'))
        self.assertEqual(config_mod.notification_cursor(self.store), 'c1')
        changes = []
        self.controller.notification_pause_changed.connect(changes.append)
        self.controller.do_set_notifications_paused(False)
        self.assertEqual(changes, [False])
        self.assertFalse(config_mod.notification_paused(self.store))

    def test_network_failure_keeps_cursor_and_is_quiet(self):
        config_mod.save_notification_cursor(self.store, 'c1')
        self.client.notification_error = NetworkError('offline')
        self.assertIsNone(self.controller.do_poll_notifications())
        self.assertEqual(config_mod.notification_cursor(self.store), 'c1')
        self.client.notification_error = ApiError(500, 'internal', 'boom')
        self.assertIsNone(self.controller.do_poll_notifications())
        self.assertEqual(config_mod.notification_cursor(self.store), 'c1')

    def test_404_disables_silently(self):
        self.client.notifications_errors = [ApiError(404, 'not_found', 'x')]
        self.assertIsNone(self.controller.do_poll_notifications())
        self.assertEqual(len(self.client.notification_calls), 1)
        self.assertIsNone(self.controller.do_poll_notifications())
        self.assertEqual(len(self.client.notification_calls), 1)
        self.assertEqual(self.controller.state, 'settings')

    def test_400_clears_cursor_and_retries_once(self):
        config_mod.save_notification_cursor(self.store, 'bad')
        self.client.notifications_errors = [
            ApiError(400, 'bad_message', 'bad'),
            None,
        ]
        self.client.notifications_payloads = [
            {'notifications': [self.event('n1')], 'next_cursor': 'c1'}]
        self.controller.do_poll_notifications()
        self.assertEqual(self.client.notification_calls[0][1], 'bad')
        self.assertEqual(self.client.notification_calls[1][1], None)
        self.assertEqual(config_mod.notification_cursor(self.store), 'c1')
        # A repeated 400 disables the feature cleanly.
        config_mod.save_notification_cursor(self.store, 'bad')
        self.client.notifications_errors = [
            ApiError(400, 'bad_message', 'x'),
            ApiError(400, 'bad_message', 'x'),
        ]
        before = len(self.client.notification_calls)
        self.controller.do_poll_notifications()
        self.assertEqual(len(self.client.notification_calls), before + 2)
        self.controller.do_poll_notifications()
        self.assertEqual(len(self.client.notification_calls), before + 2)

    def test_401_clears_notification_state_and_returns_to_login(self):
        config_mod.save_notification_cursor(self.store, 'c1')
        self.controller.notification_store.add(self.event('old'))
        self.client.notifications_errors = [ApiError(401, 'bad_token', 'x')]
        self.assertIsNone(self.controller.do_poll_notifications())
        self.assertEqual(self.controller.state, 'login')
        self.assertIsNone(config_mod.notification_cursor(self.store))
        self.assertFalse(self.controller.notification_store.is_seen('old'))

    def test_426_enters_update_required(self):
        self.client.notifications_errors = [
            ApiError(426, 'upgrade_required', 'x', min_supported='0.2.0')]
        self.controller.do_poll_notifications()
        self.assertEqual(self.controller.state, 'update_required')

    def test_logout_clears_seen_and_cursor_but_keeps_pause(self):
        config_mod.save_notification_paused(self.store, True)
        config_mod.save_notification_cursor(self.store, 'c1')
        self.controller.notification_store.add(self.event('n1'))
        self.controller.do_logout()
        self.assertIsNone(config_mod.notification_cursor(self.store))
        self.assertFalse(self.controller.notification_store.is_seen('n1'))
        self.assertTrue(config_mod.notification_paused(self.store))

    def test_seen_survives_restart_without_history(self):
        config_mod.save_notification_cursor(self.store, 'c1')
        self.client.notifications_payloads = [
            {'notifications': [self.event('n1')], 'next_cursor': 'c1'}]
        self.controller.do_poll_notifications()
        restarted = Controller(
            self.store, client_factory=lambda: self.client,
            notifications_root=self.root,
            capture_out_root=self.temporary.name,
            diagnostics_root=Path(self.temporary.name) / 'diag',
            log_dir=Path(self.temporary.name) / 'logs',
            local_presence=lambda: True)
        self.assertTrue(restarted.notification_store.is_seen('n1'))
        stored = json.loads((self.root / 'notifications.json').read_text())
        self.assertEqual(stored, {'seen': ['n1']})


if __name__ == '__main__':
    unittest.main()
