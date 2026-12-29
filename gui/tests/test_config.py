import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gui import config


class _BrokenKeyring:
    """Simulates keyring failures (e.g. packaged app rejected by Keychain ACL)."""

    def get_password(self, service, key):
        raise RuntimeError('keychain refused')

    def set_password(self, service, key, value):
        raise RuntimeError('keychain refused')

    def delete_password(self, service, key):
        raise RuntimeError('keychain refused')


class MemoryStoreTests(unittest.TestCase):
    def test_roundtrip_and_clear(self):
        store = config.MemoryConfigStore()
        self.assertEqual(config.load_state(store),
                         {'server_url': None, 'device_token': None,
                          'auto_connect': True})
        config.save_auto_connect(store, True)
        self.assertTrue(config.load_state(store)['auto_connect'])
        config.save_auto_connect(store, False)
        self.assertFalse(config.load_state(store)['auto_connect'])
        config.save_server_url(store, 'https://advisor.internal/')
        self.assertEqual(config.load_state(store)['server_url'],
                         'https://advisor.internal')
        config.save_device_token(store, 'dt-abc')
        self.assertEqual(config.load_state(store)['device_token'], 'dt-abc')
        config.clear_device_token(store)
        self.assertIsNone(config.load_state(store)['device_token'])

    def test_tray_hint_flag_persists(self):
        store = config.MemoryConfigStore()
        self.assertFalse(config.tray_hint_shown(store))
        config.mark_tray_hint_shown(store)
        self.assertTrue(config.tray_hint_shown(store))

    def test_server_url_validation(self):
        store = config.MemoryConfigStore()
        for bad in ('', 'advisor.internal', 'ftp://x', None, 7, 'x' * 600):
            with self.assertRaises(ValueError, msg=repr(bad)):
                config.save_server_url(store, bad)

    def test_default_server_url_is_valid(self):
        self.assertEqual(config.normalize_server_url(config.DEFAULT_SERVER_URL),
                         config.DEFAULT_SERVER_URL)

    def test_server_url_env_override(self):
        store = config.MemoryConfigStore()
        config.save_server_url(store, 'https://custom.internal')
        self.assertEqual(config.server_url(store), 'https://custom.internal')
        with mock.patch.dict(os.environ, {config.SERVER_URL_ENV: 'https://dev.internal/'}):
            self.assertEqual(config.server_url(store), 'https://dev.internal')
        with mock.patch.dict(os.environ, {config.SERVER_URL_ENV: 'ftp://bad'}):
            self.assertEqual(config.server_url(store), 'https://custom.internal')
        with mock.patch.dict(os.environ, {config.SERVER_URL_ENV: ''}):
            self.assertEqual(config.server_url(store), 'https://custom.internal')

    def test_device_token_validation(self):
        store = config.MemoryConfigStore()
        for bad in ('', None, 5):
            with self.assertRaises(ValueError, msg=repr(bad)):
                config.save_device_token(store, bad)

    def test_keyring_store_falls_back_to_memory(self):
        store = config.KeyringConfigStore()
        with mock.patch.dict(sys.modules, {'keyring': _BrokenKeyring()}):
            store.set('server_url', 'https://x')
            self.assertEqual(store.get('server_url'), 'https://x')
            store.delete('server_url')
            self.assertIsNone(store.get('server_url'))


class _FakeKeyring:
    """Dict-backed keyring stand-in (patched into sys.modules)."""

    def __init__(self):
        self.items = {}

    def get_password(self, service, key):
        return self.items.get((service, key))

    def set_password(self, service, key, value):
        self.items[(service, key)] = value

    def delete_password(self, service, key):
        self.items.pop((service, key), None)


@unittest.skipIf(os.name == 'nt', 'macOS file store requires POSIX permissions')
class FileStoreTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / 'gui'

    def test_settings_and_credentials_persist_separately_across_restarts(self):
        store = config.FileConfigStore(self.root)
        config.save_server_url(store, 'https://advisor.internal/')
        config.save_device_token(store, 'dt-test')
        config.save_auto_connect(store, True)
        config.mark_tray_hint_shown(store)
        config.save_deferred_version(store, '0.1.9')
        settings = json.loads((self.root / 'config.json').read_text())
        credentials = json.loads((self.root / 'credentials.json').read_text())
        self.assertNotIn(config.KEY_DEVICE_TOKEN, settings)
        self.assertEqual(credentials, {config.KEY_DEVICE_TOKEN: 'dt-test'})
        restarted = config.FileConfigStore(self.root)
        self.assertEqual(config.load_state(restarted), {
            'server_url': 'https://advisor.internal',
            'device_token': 'dt-test', 'auto_connect': True})
        self.assertTrue(config.tray_hint_shown(restarted))
        self.assertEqual(config.deferred_version(restarted), '0.1.9')

    def test_private_permissions_even_with_permissive_umask_and_existing_files(self):
        self.root.mkdir(mode=0o755)
        settings = self.root / 'config.json'
        settings.write_text('{}')
        settings.chmod(0o644)
        old_umask = os.umask(0)
        try:
            store = config.FileConfigStore(self.root)
            config.save_device_token(store, 'dt-test')
            config.save_server_url(store, 'https://advisor.internal')
        finally:
            os.umask(old_umask)
        self.assertEqual(stat.S_IMODE(self.root.stat().st_mode), 0o700)
        for name in ('config.json', 'credentials.json'):
            self.assertEqual(stat.S_IMODE((self.root / name).stat().st_mode), 0o600)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()),
                         ['config.json', 'credentials.json'])

    def test_logout_persists_and_keeps_settings(self):
        store = config.FileConfigStore(self.root)
        config.save_server_url(store, 'https://advisor.internal')
        config.save_device_token(store, 'dt-test')
        config.clear_device_token(store)
        restarted = config.FileConfigStore(self.root)
        self.assertIsNone(restarted.get(config.KEY_DEVICE_TOKEN))
        self.assertEqual(restarted.get(config.KEY_SERVER_URL), 'https://advisor.internal')

    def test_failed_write_preserves_previous_file_and_cached_token(self):
        store = config.FileConfigStore(self.root)
        config.save_device_token(store, 'dt-old')
        with mock.patch('gui.config.os.replace', side_effect=OSError('disk error')):
            with self.assertRaises(OSError):
                config.save_device_token(store, 'dt-new')
            with self.assertRaises(OSError):
                config.clear_device_token(store)
        self.assertEqual(store.get(config.KEY_DEVICE_TOKEN), 'dt-old')
        self.assertEqual(config.FileConfigStore(self.root).get(config.KEY_DEVICE_TOKEN),
                         'dt-old')
        self.assertEqual([p.name for p in self.root.iterdir()], ['credentials.json'])

    def test_reads_use_cache(self):
        store = config.FileConfigStore(self.root)
        config.save_device_token(store, 'dt-test')
        with mock.patch('gui.config.os.open', side_effect=AssertionError('extra read')):
            self.assertEqual(store.get(config.KEY_DEVICE_TOKEN), 'dt-test')
            self.assertEqual(store.get(config.KEY_DEVICE_TOKEN), 'dt-test')

    def test_invalid_files_reset_without_logging_contents(self):
        self.root.mkdir()
        for invalid in ('{"device_token": "dt-secret"', '[]', '\ufffd'):
            with self.subTest(invalid=invalid):
                (self.root / 'credentials.json').write_text(invalid)
                with self.assertLogs('gui.config', level='WARNING') as logs:
                    store = config.FileConfigStore(self.root)
                self.assertIsNone(store.get(config.KEY_DEVICE_TOKEN))
                self.assertNotIn('dt-secret', str(logs.output))

    def test_rejects_symlinked_credentials_without_changing_target(self):
        self.root.mkdir()
        target = self.root.parent / 'other.json'
        target.write_text('{}')
        target.chmod(0o644)
        (self.root / 'credentials.json').symlink_to(target)
        with self.assertRaises(OSError):
            config.FileConfigStore(self.root)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o644)

    def test_macos_default_store_skips_keyring_and_retains_login_on_next_launch(self):
        keyring = mock.Mock()
        with mock.patch('gui.config.sys.platform', 'darwin'), \
                mock.patch('gui.config.Path.home', return_value=self.root.parent), \
                mock.patch.dict(sys.modules, {'keyring': keyring}), \
                mock.patch('gui.config.migrate_legacy_service') as migrate:
            first = config.default_store()
            self.assertIsInstance(first, config.FileConfigStore)
            self.assertIsNone(config.load_state(first)['device_token'])
            config.save_device_token(first, 'dt-new-login')
            config.save_auto_connect(first, True)
            restarted = config.default_store()
            self.assertEqual(config.load_state(restarted)['device_token'], 'dt-new-login')
            self.assertTrue(config.load_state(restarted)['auto_connect'])
            config.clear_device_token(restarted)
            self.assertIsNone(config.load_state(config.default_store())['device_token'])
            migrate.assert_not_called()
            self.assertEqual(keyring.mock_calls, [])


class LegacyServiceMigrationTests(unittest.TestCase):
    def setUp(self):
        self.fake = _FakeKeyring()
        self._saved = sys.modules.get('keyring')
        sys.modules['keyring'] = self.fake

    def tearDown(self):
        if self._saved is None:
            sys.modules.pop('keyring', None)
        else:
            sys.modules['keyring'] = self._saved

    def test_migrates_legacy_entries(self):
        self.fake.items[(config.LEGACY_SERVICE, config.KEY_SERVER_URL)] = \
            'https://advisor.internal'
        self.fake.items[(config.LEGACY_SERVICE, config.KEY_DEVICE_TOKEN)] = 'dt-old'
        store = config.KeyringConfigStore()
        config.migrate_legacy_service(store)
        state = config.load_state(store)
        self.assertEqual(state['server_url'], 'https://advisor.internal')
        self.assertEqual(state['device_token'], 'dt-old')

    def test_existing_new_service_wins(self):
        self.fake.items[(config.LEGACY_SERVICE, config.KEY_SERVER_URL)] = 'https://old'
        self.fake.items[(config.SERVICE, config.KEY_SERVER_URL)] = 'https://new'
        config.migrate_legacy_service(config.KeyringConfigStore())
        self.assertEqual(self.fake.items[(config.SERVICE, config.KEY_SERVER_URL)],
                         'https://new')

    def test_no_legacy_entries_is_noop(self):
        store = config.KeyringConfigStore()
        config.migrate_legacy_service(store)
        self.assertEqual(config.load_state(store),
                         {'server_url': None, 'device_token': None,
                          'auto_connect': True})

    def test_migration_runs_once_so_cleared_credentials_stay_cleared(self):
        self.fake.items[(config.LEGACY_SERVICE, config.KEY_SERVER_URL)] = \
            'http://meeting-advisor.nioint.com'
        self.fake.items[(config.LEGACY_SERVICE, config.KEY_DEVICE_TOKEN)] = 'dt-old'
        store = config.KeyringConfigStore()
        config.migrate_legacy_service(store)
        config.clear_device_token(store)
        config.migrate_legacy_service(store)  # next startup must not re-import
        self.assertIsNone(store.get(config.KEY_DEVICE_TOKEN))
        self.assertEqual(store.get(config.KEY_LEGACY_MIGRATED), 'true')

    def test_upgrades_obsolete_default_url_and_drops_token(self):
        old = config.OBSOLETE_DEFAULT_SERVER_URLS[0]
        self.fake.items[(config.SERVICE, config.KEY_SERVER_URL)] = old
        self.fake.items[(config.SERVICE, config.KEY_DEVICE_TOKEN)] = 'dt-old'
        store = config.KeyringConfigStore()
        config.upgrade_obsolete_default_url(store)
        self.assertEqual(store.get(config.KEY_SERVER_URL), config.DEFAULT_SERVER_URL)
        self.assertIsNone(store.get(config.KEY_DEVICE_TOKEN))

    def test_default_store_upgrades_obsolete_default_url(self):
        old = config.OBSOLETE_DEFAULT_SERVER_URLS[0]
        self.fake.items[(config.SERVICE, config.KEY_SERVER_URL)] = old
        with mock.patch('gui.config.sys.platform', 'win32'):
            store = config.default_store()
        self.assertIsInstance(store, config.KeyringConfigStore)
        self.assertEqual(store.get(config.KEY_SERVER_URL), config.DEFAULT_SERVER_URL)

    def test_keeps_custom_server_url(self):
        self.fake.items[(config.SERVICE, config.KEY_SERVER_URL)] = \
            'https://custom.internal'
        store = config.KeyringConfigStore()
        config.upgrade_obsolete_default_url(store)
        config.upgrade_local_dev_server_url(store)
        self.assertEqual(store.get(config.KEY_SERVER_URL), 'https://custom.internal')

    def test_upgrades_local_dev_server_url_and_drops_token(self):
        for local in ('http://127.0.0.1:8380', 'http://localhost:8000/',
                      'http://[::1]:8000', 'http://0.0.0.0:8380',
                      'https://127.0.0.2:9000'):
            with self.subTest(local=local):
                store = config.MemoryConfigStore()
                config.save_server_url(store, local)
                config.save_device_token(store, 'dt-local')
                config.upgrade_local_dev_server_url(store)
                self.assertEqual(store.get(config.KEY_SERVER_URL),
                                 config.DEFAULT_SERVER_URL)
                self.assertIsNone(store.get(config.KEY_DEVICE_TOKEN))

    def test_keeps_remote_server_url_when_upgrading_local_dev(self):
        store = config.MemoryConfigStore()
        config.save_server_url(store, 'https://advisor.internal')
        config.save_device_token(store, 'dt-remote')
        config.upgrade_local_dev_server_url(store)
        self.assertEqual(store.get(config.KEY_SERVER_URL), 'https://advisor.internal')
        self.assertEqual(store.get(config.KEY_DEVICE_TOKEN), 'dt-remote')

    def test_default_store_upgrades_local_dev_server_url(self):
        self.fake.items[(config.SERVICE, config.KEY_SERVER_URL)] = 'http://127.0.0.1:8380'
        self.fake.items[(config.SERVICE, config.KEY_DEVICE_TOKEN)] = 'dt-local'
        with mock.patch('gui.config.sys.platform', 'win32'):
            store = config.default_store()
        self.assertEqual(store.get(config.KEY_SERVER_URL), config.DEFAULT_SERVER_URL)
        self.assertIsNone(store.get(config.KEY_DEVICE_TOKEN))

    def test_keyring_failure_falls_back_without_crash(self):
        store = config.KeyringConfigStore()
        with mock.patch.dict(sys.modules, {'keyring': _BrokenKeyring()}):
            self.assertIsNone(store.get('server_url'))  # used to AttributeError
            store.set('device_token', 'dt-abc')
            self.assertEqual(store.get('device_token'), 'dt-abc')
            store.delete('device_token')
            self.assertIsNone(store.get('device_token'))
        # fallback is sticky after the first failure
        store.set('server_url', 'https://y')
        self.assertEqual(store.get('server_url'), 'https://y')


if __name__ == '__main__':
    unittest.main()
