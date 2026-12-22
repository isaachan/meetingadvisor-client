"""Desktop popup card/toast behavior (offscreen Qt)."""
import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

try:
    import PySide6  # noqa: F401
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    PYSIDE_READY = True
except ImportError:
    PYSIDE_READY = False

from gui import notifications as notifications_mod

if PYSIDE_READY:
    from gui.ui import popup


@unittest.skipUnless(PYSIDE_READY, 'PySide6 not installed')
class PopupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def tearDown(self):
        for widget in QApplication.topLevelWidgets():
            widget.close()

    def event(self, **extra):
        event = {'id': 'n1', 'kind': 'reply', 'category': 'reply',
                 'title': '周会', 'meeting_no': '123456', 'session_id': 's-1',
                 'text': '建议先确认预算口径，再补充 Q3 数据。',
                 'created_at': 100.0, 'popup': True, 'cursor': 'c1'}
        event.update(extra)
        return event

    def test_reply_card_flags_close_and_plain_text(self):
        card = popup.PopupCard(self.event(text='<b>原文</b>\n第二行'),
                               persistent=True)
        self.addCleanup(card.deleteLater)
        self.assertTrue(card.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
        self.assertTrue(card.windowFlags() & Qt.WindowType.FramelessWindowHint)
        self.assertTrue(card.testAttribute(
            Qt.WidgetAttribute.WA_ShowWithoutActivating))
        self.assertEqual(card.title_label.text(), '周会')
        self.assertEqual(card.body_label.text(), '<b>原文</b>\n第二行')
        self.assertEqual(card.body_label.textFormat(),
                         Qt.TextFormat.PlainText)
        self.assertEqual(card.close_button.text(), '×')
        self.assertFalse(card._timer.isActive())
        self.assertLessEqual(card.maximumHeight(),
                             notifications_mod.CARD_MAX_HEIGHT)
        self.assertLessEqual(card.body_area.maximumHeight(),
                             notifications_mod.CARD_MAX_HEIGHT)

    def test_title_fallback_and_no_title_row(self):
        card = popup.PopupCard(self.event(**{'title': None,
                                             'meeting_no': '123456'}),
                               persistent=True)
        self.addCleanup(card.deleteLater)
        self.assertEqual(card.title_label.text(), '123456')
        self.assertFalse(card.title_label.isHidden())
        card2 = popup.PopupCard(self.event(**{'title': None,
                                              'meeting_no': None}),
                                persistent=True)
        self.addCleanup(card2.deleteLater)
        self.assertTrue(card2.title_label.isHidden())

    def test_long_text_is_capped(self):
        card = popup.PopupCard(self.event(text='很长\n' * 300),
                               persistent=True)
        self.addCleanup(card.deleteLater)
        self.assertLessEqual(card.body_area.maximumHeight(),
                             popup.BODY_MAX_HEIGHT)
        self.assertLessEqual(card.maximumHeight(),
                             notifications_mod.CARD_MAX_HEIGHT)

    def test_close_button_and_body_click_emit_signals(self):
        card = popup.PopupCard(self.event(), persistent=True)
        self.addCleanup(card.deleteLater)
        activated = []
        closed = []
        card.activated.connect(lambda: activated.append(True))
        card.closed.connect(closed.append)
        card.close_button.click()
        self.assertEqual(closed, [card])
        card2 = popup.PopupCard(self.event(), persistent=True)
        self.addCleanup(card2.deleteLater)
        seen = []
        card2.activated.connect(lambda: seen.append(True))
        card2._activate()
        self.assertEqual(seen, [True])

    def test_toast_auto_dismiss_timer(self):
        card = popup.PopupCard(self.event(category='status', kind='session.paused'),
                               persistent=False)
        self.addCleanup(card.deleteLater)
        self.assertTrue(card._timer.isActive())
        self.assertEqual(card._timer.interval(),
                         notifications_mod.TOAST_DURATION_MS)
        card.dismiss()
        self.assertFalse(card._timer.isActive())

    def test_manager_replaces_reply_and_stacks_toasts(self):
        manager = popup.PopupManager()
        self.addCleanup(manager.hide_all)
        manager.show_notification(self.event(id='n1'))
        first = manager.reply_card
        self.assertIsNotNone(first)
        manager.show_notification(self.event(id='n2', text='新 reply'))
        self.assertIsNot(manager.reply_card, first)
        self.assertEqual(manager.reply_card.notification['id'], 'n2')
        manager.show_notification(self.event(id='status1', category='status',
                                             kind='session.paused'))
        manager.show_notification(self.event(id='status2', category='notice',
                                             kind='auto_online.created'))
        self.assertEqual(len(manager.toasts), 2)
        self.assertLess(manager.toasts[0].y(), manager.toasts[1].y())
        self.assertLess(manager.reply_card.y(), manager.toasts[0].y())
        manager.hide_all()
        self.assertIsNone(manager.reply_card)
        self.assertEqual(manager.toasts, [])


if __name__ == '__main__':
    unittest.main()
