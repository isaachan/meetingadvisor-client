"""Startup registration stays per-user and respects disabled preferences."""
import plistlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from gui import autostart, config


class AutoStartTests(unittest.TestCase):
    def test_preference_defaults_on_and_preserves_explicit_off(self):
        store = config.MemoryConfigStore()
        self.assertTrue(config.auto_start_enabled(store))
        config.save_auto_start(store, False)
        self.assertFalse(config.auto_start_enabled(store))
        config.save_auto_start(store, True)
        self.assertTrue(config.auto_start_enabled(store))

    def test_source_run_does_not_register(self):
        with patch.object(sys, 'frozen', False, create=True), \
                patch.object(autostart, '_set_macos') as mac, \
                patch.object(autostart, '_set_windows') as windows:
            autostart.set_enabled(True)
        mac.assert_not_called()
        windows.assert_not_called()

    def test_macos_registers_bundle_and_removes_login_item(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            bundle = home / 'Apps with spaces' / 'MeetingAdvisor.app'
            executable = bundle / 'Contents' / 'MacOS' / 'MeetingAdvisor'
            with patch.object(sys, 'frozen', True, create=True), \
                    patch.object(sys, 'platform', 'darwin'), \
                    patch.object(sys, 'executable', str(executable)), \
                    patch.object(Path, 'home', return_value=home):
                autostart.set_enabled(True)
                path = home / 'Library' / 'LaunchAgents' / f'{autostart.LABEL}.plist'
                data = plistlib.loads(path.read_bytes())
                self.assertEqual(data['ProgramArguments'],
                                 ['/usr/bin/open', str(bundle.resolve())])
                self.assertTrue(data['RunAtLoad'])
                self.assertNotIn('KeepAlive', data)
                autostart.set_enabled(False)
                self.assertFalse(path.exists())
                autostart.set_enabled(False)  # Already absent is success.

    def test_windows_registers_quoted_executable_and_removes_value(self):
        registry = MagicMock()
        executable = r'C:\Program Files\MeetingAdvisor\MeetingAdvisor.exe'
        with patch.dict(sys.modules, winreg=registry), \
                patch.object(sys, 'frozen', True, create=True), \
                patch.object(sys, 'platform', 'win32'), \
                patch.object(sys, 'executable', executable):
            autostart.set_enabled(True)
            key = registry.CreateKeyEx.return_value.__enter__.return_value
            registry.CreateKeyEx.assert_called_with(
                registry.HKEY_CURRENT_USER, autostart.RUN_KEY, 0, registry.KEY_SET_VALUE)
            registry.SetValueEx.assert_called_once_with(
                key, autostart.RUN_NAME, 0, registry.REG_SZ, f'"{executable}"')
            autostart.set_enabled(False)
            registry.DeleteValue.assert_called_once_with(key, autostart.RUN_NAME)
            registry.DeleteValue.side_effect = FileNotFoundError
            autostart.set_enabled(False)
