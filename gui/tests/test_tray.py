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


    def test_diagnostics_menu_state_and_signals(self):
        icon = tray.TrayIcon()
        self.addCleanup(icon.tray.hide)
        self.addCleanup(icon._retry_timer.stop)
        icon.set_diagnostics(enabled=False, has_export=False)
        self.assertFalse(icon.diagnostics_action.isChecked())
        self.assertEqual(icon.diagnostics_action.text(), '开启诊断模式')
        self.assertFalse(icon.heard_action.isVisible())
        self.assertFalse(icon.export_action.isVisible())

        icon.set_diagnostics(enabled=True, has_export=True)
        self.assertTrue(icon.diagnostics_action.isChecked())
        self.assertEqual(icon.diagnostics_action.text(), '关闭诊断模式')
        self.assertTrue(icon.heard_action.isVisible())
        self.assertTrue(icon.export_action.isVisible())

        events = []
        icon.diagnostics_toggle_requested.connect(
            lambda checked: events.append(('toggle', checked)))
        icon.heard_requested.connect(lambda: events.append(('heard',)))
        icon.export_requested.connect(lambda: events.append(('export',)))
        icon.diagnostics_action.trigger()
        icon.heard_action.trigger()
        icon.export_action.trigger()
        self.assertEqual(events, [('toggle', False), ('heard',), ('export',)])

    def test_notifications_submenu_pause_and_clear_signals(self):
        icon = tray.TrayIcon()
        self.addCleanup(icon.tray.hide)
        self.addCleanup(icon._retry_timer.stop)
        entries = [
            {'title': '周会', 'text': '建议先确认预算口径',
             'created_at': 1_763_000_000.0},
            {'title': None, 'meeting_no': '123456', 'text': '已开始服务',
             'created_at': 0},
        ]
        icon.set_notifications(entries, paused=True)
        self.assertTrue(icon.pause_action.isChecked())
        self.assertTrue(icon.clear_notifications_action.isEnabled())
        actions = icon.notifications_menu.actions()
        labels = [action.text() for action in actions]
        self.assertTrue(any('周会' in label for label in labels))
        self.assertTrue(any('123456' in label for label in labels))
        self.assertEqual(labels[-1], '清空最近通知')

        events = []
        icon.notification_open_requested.connect(lambda: events.append('open'))
        icon.clear_notifications_requested.connect(lambda: events.append('clear'))
        icon.notification_pause_requested.connect(
            lambda checked: events.append(('pause', checked)))
        actions[0].trigger()
        icon.clear_notifications_action.trigger()
        icon.pause_action.trigger()
        self.assertEqual(events, ['open', 'clear', ('pause', False)])

        icon.set_notifications([], paused=False)
        self.assertFalse(icon.pause_action.isChecked())
        self.assertFalse(icon.clear_notifications_action.isEnabled())
        self.assertEqual(icon.notifications_menu.actions()[0].text(), '暂无通知')

    def test_quit_stays_last_after_diagnostics_actions(self):
        icon = tray.TrayIcon()
        self.addCleanup(icon.tray.hide)
        self.addCleanup(icon._retry_timer.stop)
        actions = [action for action in icon.menu.actions() if not action.isSeparator()]
        self.assertEqual(actions[-1].text(), '退出')

    def test_update_menu_is_state_driven(self):
        icon = tray.TrayIcon()
        self.addCleanup(icon.tray.hide)
        self.assertFalse(icon.update_action.isVisible())

        icon.set_update('有新版本 0.1.6', enabled=True)
        self.assertTrue(icon.update_action.isVisible())
        self.assertTrue(icon.update_action.isEnabled())
        self.assertEqual(icon.update_action.text(), '有新版本 0.1.6')

        icon.set_update('重启以完成更新', enabled=True)
        self.assertEqual(icon.update_action.text(), '重启以完成更新')

        icon.set_update(None)
        self.assertFalse(icon.update_action.isVisible())

    def test_update_and_about_signals(self):
        icon = tray.TrayIcon()
        self.addCleanup(icon.tray.hide)
        events = []
        icon.check_updates_requested.connect(lambda: events.append('check'))
        icon.update_requested.connect(lambda: events.append('update'))
        icon.about_requested.connect(lambda: events.append('about'))
        icon.check_update_action.trigger()
        icon.set_update('有新版本', enabled=True)
        icon.update_action.trigger()
        icon.about_action.trigger()
        self.assertEqual(events, ['check', 'update', 'about'])


if __name__ == '__main__':
    unittest.main()
