"""Tray icon/menu tests (DESIGN §6.5); run offscreen in CI."""
import os
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

try:
    import PySide6  # noqa: F401
    from PySide6.QtWidgets import QApplication
    PYSIDE_READY = True
except ImportError:
    PYSIDE_READY = False

if PYSIDE_READY:
    from gui.ui import tray


@unittest.skipUnless(PYSIDE_READY, 'PySide6 not installed')
class TrayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_badge_uses_status_color(self):
        pixmap = tray.tray_icon('#d8645e').pixmap(64, 64)
        self.assertFalse(pixmap.isNull())
        pixel = pixmap.toImage().pixelColor(47, 47)
        self.assertGreater(pixel.red(), 150)
        self.assertGreater(pixel.red(), pixel.green() * 1.3)
        self.assertGreater(pixel.red(), pixel.blue() * 1.3)

    def test_falls_back_to_drawn_tile_without_logo(self):
        with patch.object(tray, 'brand_pixmap', return_value=None):
            pixmap = tray.tray_icon('#123456').pixmap(64, 64)
        pixel = pixmap.toImage().pixelColor(32, 8)
        self.assertGreater(pixel.blue(), 150)

    def test_ensure_visible_rechecks_availability_and_retries(self):
        icon = tray.TrayIcon()
        self.addCleanup(icon.tray.hide)
        self.addCleanup(icon._retry_timer.stop)
        with patch.object(tray.QSystemTrayIcon, 'isSystemTrayAvailable',
                          return_value=False):
            self.assertFalse(icon.ensure_visible())
            self.assertFalse(icon.available)
        with patch.object(tray.QSystemTrayIcon, 'isSystemTrayAvailable',
                          return_value=True), \
                patch.object(icon.tray, 'show') as show, \
                patch.object(icon.tray, 'isVisible',
                             side_effect=[False, True]):
            self.assertTrue(icon.ensure_visible())
            show.assert_called_once()
            self.assertTrue(icon.available)

    def test_menu_reflects_connection_state(self):
        icon = tray.TrayIcon()
        self.addCleanup(icon.tray.hide)
        icon.set_state(color='#38a976', label='已上线', title='周会',
                       capturing=True, can_connect=False)
        self.assertTrue(icon.disconnect_action.isVisible())
        self.assertTrue(icon.disconnect_action.isEnabled())
        self.assertFalse(icon.connect_action.isVisible())
        self.assertIn('周会', icon.tray.toolTip())

        icon.set_state(color='#b7c0ca', label='已断开',
                       capturing=False, can_connect=True)
        self.assertTrue(icon.connect_action.isVisible())
        self.assertTrue(icon.connect_action.isEnabled())
        self.assertFalse(icon.disconnect_action.isVisible())

    def test_auto_mode_offers_stop_then_explicit_reconnect(self):
        icon = tray.TrayIcon()
        self.addCleanup(icon.tray.hide)
        self.addCleanup(icon._retry_timer.stop)
        icon.set_state(color='#38a976', label='已上线', title='周会',
                       capturing=True, can_connect=True, auto_connect=True)
        self.assertTrue(icon.disconnect_action.isVisible())
        self.assertTrue(icon.disconnect_action.isEnabled())
        self.assertEqual(icon.disconnect_action.text(), '停止本次连接')
        self.assertFalse(icon.connect_action.isEnabled())
        icon.set_state(color='#b7c0ca', label='本次已停止', stopped=True,
                       capturing=False, can_connect=True, auto_connect=True)
        self.assertTrue(icon.connect_action.isEnabled())
        self.assertEqual(icon.connect_action.text(), '重新连接')

        icon.set_state(color='#b7c0ca', label='已断开',
                       capturing=False, can_connect=True, auto_connect=True)
        self.assertFalse(icon.connect_action.isVisible())
        self.assertFalse(icon.connect_action.isEnabled())
        icon.set_state(color='#b7c0ca', label='已断开',
                       capturing=False, can_connect=True, auto_connect=False)
        self.assertTrue(icon.connect_action.isEnabled())

    def test_tray_does_not_assign_platform_context_menu(self):
        icon = tray.TrayIcon()
        self.addCleanup(icon.tray.hide)
        self.addCleanup(icon._retry_timer.stop)
        self.assertIsNone(icon.tray.contextMenu())

    def test_left_click_and_double_click_open_only(self):
        icon = tray.TrayIcon()
        self.addCleanup(icon.tray.hide)
        self.addCleanup(icon._retry_timer.stop)
        opens = []
        icon.open_requested.connect(lambda: opens.append(True))
        with patch.object(icon.menu, 'popup') as popup:
            icon._on_activated(tray.QSystemTrayIcon.ActivationReason.Trigger)
            icon._on_activated(
                tray.QSystemTrayIcon.ActivationReason.DoubleClick)
            popup.assert_not_called()
        self.assertEqual(len(opens), 2)

    def test_right_click_pops_menu_without_opening(self):
        icon = tray.TrayIcon()
        self.addCleanup(icon.tray.hide)
        self.addCleanup(icon._retry_timer.stop)
        opens = []
        icon.open_requested.connect(lambda: opens.append(True))
        with patch.object(icon.menu, 'popup') as popup:
            icon._on_activated(tray.QSystemTrayIcon.ActivationReason.Context)
        popup.assert_called_once()
        self.assertEqual(opens, [])

    def test_middle_click_is_ignored(self):
        icon = tray.TrayIcon()
        self.addCleanup(icon.tray.hide)
        self.addCleanup(icon._retry_timer.stop)
        opens = []
        icon.open_requested.connect(lambda: opens.append(True))
        with patch.object(icon.menu, 'popup') as popup:
            icon._on_activated(
                tray.QSystemTrayIcon.ActivationReason.MiddleClick)
        popup.assert_not_called()
        self.assertEqual(opens, [])


    def test_menu_keeps_only_core_entry_points(self):
        icon = tray.TrayIcon()
        self.addCleanup(icon.tray.hide)
        self.addCleanup(icon._retry_timer.stop)
        texts = [action.text() for action in icon.menu.actions()
                 if not action.isSeparator()]
        self.assertEqual(texts, ['连接', '断开', '设置', '检查更新', '退出'])
        for removed in ('打开会参谋', '关于', '有新版本', '暂停桌面弹出',
                        '开启诊断模式', '我能听到对方', '导出诊断包…',
                        '最近通知'):
            self.assertNotIn(removed, texts)

    def test_quit_stays_last(self):
        icon = tray.TrayIcon()
        self.addCleanup(icon.tray.hide)
        self.addCleanup(icon._retry_timer.stop)
        actions = [action for action in icon.menu.actions() if not action.isSeparator()]
        self.assertEqual(actions[-1].text(), '退出')

    def test_update_menu_is_state_driven(self):
        icon = tray.TrayIcon()
        self.addCleanup(icon.tray.hide)
        self.assertEqual(len([action for action in icon.menu.actions()
                              if not action.isSeparator()]), 5)

        icon.set_update('发现新版本 (v0.1.17 -> v0.1.18)', enabled=True)
        self.assertTrue(icon.check_update_action.isEnabled())
        self.assertEqual(icon.check_update_action.text(),
                         '发现新版本 (v0.1.17 -> v0.1.18)')

        icon.set_update('正在下载更新…', enabled=False)
        self.assertFalse(icon.check_update_action.isEnabled())
        self.assertEqual(icon.check_update_action.text(), '正在下载更新…')

        icon.set_update('检查更新（v0.1.18）', enabled=True)
        self.assertEqual(icon.check_update_action.text(), '检查更新（v0.1.18）')
        self.assertTrue(icon.check_update_action.isEnabled())

    def test_update_signals(self):
        icon = tray.TrayIcon()
        self.addCleanup(icon.tray.hide)
        events = []
        icon.update_requested.connect(lambda: events.append('update'))
        icon.check_update_action.trigger()
        self.assertEqual(events, ['update'])


if __name__ == '__main__':
    unittest.main()
