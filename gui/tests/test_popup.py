"""Desktop popup card/toast behavior (offscreen Qt)."""
import os
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

try:
    import PySide6  # noqa: F401
    from PySide6.QtCore import QRect, Qt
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

    def test_reply_and_toast_have_distinct_look_and_feel(self):
        reply = popup.PopupCard(self.event(), persistent=True)
        self.addCleanup(reply.deleteLater)
        toast = popup.PopupCard(
            self.event(id='status1', category='status', kind='session.running'),
            persistent=False)
        self.addCleanup(toast.deleteLater)
        self.assertEqual(reply.frame.objectName(), 'replyCard')
        self.assertEqual(toast.frame.objectName(), 'toastCard')
        self.assertEqual(reply.width(), popup.REPLY_CARD_WIDTH)
        self.assertEqual(toast.width(), popup.TOAST_CARD_WIDTH)
        self.assertLess(popup.TOAST_CARD_WIDTH, popup.REPLY_CARD_WIDTH)
        self.assertLess(popup.TOAST_MAX_HEIGHT,
                        notifications_mod.CARD_MAX_HEIGHT)
        self.assertIn('#3D7BFF', reply.frame.styleSheet())
        self.assertNotIn('#3D7BFF', toast.frame.styleSheet())
        self.assertIsNone(reply.dot_label)
        self.assertIsNotNone(toast.dot_label)
        self.assertIn('#3DDC84', toast.dot_label.styleSheet())
        self.assertIn('14px', reply.body_label.styleSheet())
        self.assertIn('12px', toast.body_label.styleSheet())

    def test_toast_dot_colors_follow_notification_kind(self):
        cases = {
            'session.running': '#3DDC84',
            'session.paused': '#F5A623',
            'session.draining': '#F5A623',
            'session.ended': '#9AA4B2',
            'auto_online.created': '#3D7BFF',
            'auto_online.switch_failed': '#FF5A5F',
            'session.binding_mismatch': '#FF5A5F',
            'authorization.notice': '#F5C451',
            'unknown.kind': popup.DEFAULT_TOAST_DOT_COLOR,
        }
        for kind, color in cases.items():
            self.assertEqual(popup.toast_dot_color({'kind': kind}), color)
        self.assertEqual(popup.toast_dot_color({}),
                         popup.DEFAULT_TOAST_DOT_COLOR)

    def test_mixed_width_cards_share_the_right_edge(self):
        manager = popup.PopupManager()
        self.addCleanup(manager.hide_all)
        manager.show_notification(self.event(id='n1'))
        manager.show_notification(self.event(id='status1', category='status',
                                             kind='session.paused'))
        reply = manager.reply_cards[0]
        toast = manager.toasts[0]
        self.assertEqual(reply.x() + reply.width(),
                         toast.x() + toast.width())
        self.assertLess(reply.y(), toast.y())

    def test_manager_stacks_replies_fifo_and_keeps_toasts_below(self):
        manager = popup.PopupManager()
        self.addCleanup(manager.hide_all)
        manager.show_notification(self.event(id='n1', text='第一条'))
        first = manager.reply_cards[0]
        manager.show_notification(self.event(id='n2', text='新 reply'))
        self.assertEqual([card.notification['id']
                          for card in manager.reply_cards], ['n1', 'n2'])
        self.assertIs(manager.reply_cards[0], first)
        manager.show_notification(self.event(id='status1', category='status',
                                             kind='session.paused'))
        manager.show_notification(self.event(id='status2', category='notice',
                                             kind='auto_online.created'))
        self.assertEqual(len(manager.toasts), 2)
        self.assertLess(manager.reply_cards[0].y(),
                        manager.reply_cards[1].y())
        self.assertLess(manager.reply_cards[1].y(), manager.toasts[0].y())
        self.assertLess(manager.toasts[0].y(), manager.toasts[1].y())
        screen = (popup.QApplication.screenAt(popup.QCursor.pos()) or
                  popup.QApplication.primaryScreen()).availableGeometry()
        newest = manager.reply_cards[-1]
        self.assertLessEqual(newest.y() + newest.height(), screen.bottom())

    def test_manager_caps_replies_at_max_and_drops_oldest(self):
        manager = popup.PopupManager()
        self.addCleanup(manager.hide_all)
        for index in range(popup.MAX_REPLIES + 2):
            manager.show_notification(self.event(id=f'n{index}'))
        self.assertEqual(
            [card.notification['id'] for card in manager.reply_cards],
            [f'n{index}' for index in range(2, popup.MAX_REPLIES + 2)])

    def test_closing_one_reply_keeps_the_others(self):
        manager = popup.PopupManager()
        self.addCleanup(manager.hide_all)
        for index in range(3):
            manager.show_notification(self.event(id=f'n{index}'))
        middle = manager.reply_cards[1]
        middle.close_button.click()
        self.assertEqual([card.notification['id']
                          for card in manager.reply_cards], ['n0', 'n2'])

    def test_toast_keeps_a_slot_when_replies_fill_the_screen(self):
        class FakeScreen:
            def __init__(self, rect):
                self.rect = rect

            def availableGeometry(self):
                return self.rect

        screen = FakeScreen(QRect(0, 0, 1200, 4000))
        manager = popup.PopupManager()
        self.addCleanup(manager.hide_all)
        with patch.object(popup.QApplication, 'screenAt', return_value=screen):
            for index in range(popup.MAX_REPLIES):
                manager.show_notification(self.event(
                    id=f'n{index}', text=f'第 {index} 条 reply'))
            manager.show_notification(self.event(
                id='status1', category='status', kind='session.running',
                text='会议状态变化'))
            self.assertEqual(len(manager.reply_cards), popup.MAX_REPLIES)
            self.assertEqual(len(manager.toasts), 1)
            reply_total = sum(card.height() for card in manager.reply_cards)
            reply_total += popup.SPACING * (len(manager.reply_cards) - 1)
            screen.rect = QRect(0, 0, 1200,
                                reply_total + 2 * popup.MARGIN + 1)
            manager._layout()
            self.assertEqual(len(manager.toasts), 1)
            self.assertLess(len(manager.reply_cards), popup.MAX_REPLIES)
            self.assertEqual(manager.reply_cards[-1].notification['id'],
                             f'n{popup.MAX_REPLIES - 1}')

    def test_fit_newest_first_prefers_newest_cards(self):
        heights = [100, 100, 100]
        self.assertEqual(popup.fit_newest_first(heights, 500), (3, 324))
        self.assertEqual(popup.fit_newest_first(heights, 250), (2, 212))
        self.assertEqual(popup.fit_newest_first(heights, 50), (1, 100))
        self.assertEqual(popup.fit_newest_first(heights, 50,
                                                keep_newest=False), (0, 0))

    def test_layout_drops_oldest_replies_when_screen_budget_is_short(self):
        manager = popup.PopupManager()
        self.addCleanup(manager.hide_all)
        for index in range(3):
            manager.show_notification(self.event(id=f'n{index}'))
        with patch.object(popup, 'MARGIN', 10000):
            manager._layout()
        self.assertEqual([card.notification['id']
                          for card in manager.reply_cards], ['n2'])
        manager.hide_all()
        self.assertEqual(manager.reply_cards, [])
        self.assertEqual(manager.toasts, [])

if __name__ == '__main__':
    unittest.main()
