"""Platform policy: retention roots and minimization behavior."""
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from gui import platforms


class PlatformPolicyTests(unittest.TestCase):
    def test_windows_uses_tray_and_localappdata(self):
        with patch('gui.platforms.sys.platform', 'win32'), \
                patch.dict(os.environ, {'LOCALAPPDATA': '/tmp/localappdata'}):
            self.assertTrue(platforms.minimize_to_tray())
            self.assertEqual(platforms.capture_root(),
                             Path('/tmp/localappdata/gui/recorder/audio'))
            self.assertEqual(platforms.log_root(),
                             Path('/tmp/localappdata/gui/logs'))
            self.assertEqual(platforms.diagnostics_root(),
                             Path('/tmp/localappdata/gui/diagnostics'))
            self.assertEqual(platforms.update_root(),
                             Path('/tmp/localappdata/gui/updates'))

    def test_windows_falls_back_to_home_without_localappdata(self):
        with patch('gui.platforms.sys.platform', 'win32'), \
                patch.dict(os.environ, {'LOCALAPPDATA': ''}):
            self.assertEqual(platforms.capture_root(),
                             Path.home() / 'AppData/Local/gui/recorder/audio')
            self.assertEqual(platforms.log_root(),
                             Path.home() / 'AppData/Local/gui/logs')
            self.assertEqual(platforms.diagnostics_root(),
                             Path.home() / 'AppData/Local/gui/diagnostics')
            self.assertEqual(platforms.update_root(),
                             Path.home() / 'AppData/Local/gui/updates')

    def test_macos_uses_native_minimize_and_application_support(self):
        with patch('gui.platforms.sys.platform', 'darwin'):
            self.assertFalse(platforms.minimize_to_tray())
            self.assertEqual(platforms.capture_root(),
                             Path.home() / 'Library/Application Support/gui/recorder/audio')
            self.assertEqual(platforms.log_root(),
                             Path.home() / 'Library/Application Support/gui/logs')
            self.assertEqual(platforms.diagnostics_root(),
                             Path.home() / 'Library/Application Support/gui/diagnostics')
            self.assertEqual(platforms.update_root(),
                             Path.home() / 'Library/Application Support/gui/updates')

    def test_generic_uses_tray_and_home_state(self):
        with patch('gui.platforms.sys.platform', 'linux'):
            self.assertTrue(platforms.minimize_to_tray())
            self.assertEqual(platforms.capture_root(),
                             Path.home() / '.local/state/gui/recorder/audio')
            self.assertEqual(platforms.log_root(),
                             Path.home() / '.local/state/gui/logs')
            self.assertEqual(platforms.diagnostics_root(),
                             Path.home() / '.local/state/gui/diagnostics')
            self.assertEqual(platforms.update_root(),
                             Path.home() / '.local/state/gui/updates')

    def test_macos_configures_accessory_activation_policy(self):
        from gui.platforms import macos

        calls = []

        class FakeObjC:
            def cls(self, name):
                return 1

            def ptr(self, ptr, selector):
                return 7

            def responds(self, ptr, selector):
                return True

            def void_long(self, ptr, selector, value):
                calls.append((selector, value))

            def long(self, ptr, selector):
                return macos.ACCESSORY_ACTIVATION_POLICY

        with patch('gui.platforms.sys.platform', 'darwin'), \
                patch.object(macos, '_OBJC', FakeObjC()):
            self.assertTrue(platforms.configure_accessory_application())
        self.assertEqual(calls, [('setActivationPolicy:',
                                  macos.ACCESSORY_ACTIVATION_POLICY)])
        with patch('gui.platforms.sys.platform', 'linux'):
            self.assertFalse(platforms.configure_accessory_application())

    def test_macos_popup_collection_behavior_drops_move_to_active_space(self):
        from gui.platforms import macos

        behavior = macos.MOVE_TO_ACTIVE_SPACE | macos.FULL_SCREEN_AUXILIARY
        wanted = macos.popup_collection_behavior(behavior)
        self.assertEqual(wanted, macos.CAN_JOIN_ALL_SPACES |
                         macos.STATIONARY | macos.FULL_SCREEN_AUXILIARY)
        self.assertFalse(wanted & macos.MOVE_TO_ACTIVE_SPACE)
        self.assertEqual(macos.popup_collection_behavior(wanted), wanted)

    def test_installer_dispatch(self):
        from gui.platforms.generic import GenericInstaller
        from gui.platforms.macos import MacInstaller
        from gui.platforms.windows import WindowsInstaller

        with patch('gui.platforms.sys.platform', 'linux'):
            self.assertIsInstance(platforms.installer(), GenericInstaller)
        with patch('gui.platforms.sys.platform', 'darwin'):
            self.assertIsInstance(platforms.installer(), MacInstaller)
        with patch('gui.platforms.sys.platform', 'win32'):
            self.assertIsInstance(platforms.installer(), WindowsInstaller)


if __name__ == '__main__':
    unittest.main()
