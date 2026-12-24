"""Always-on-top desktop popup card / toast for meeting notifications."""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import QEvent, QObject, QTimer, Qt, Signal
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QScrollArea, QVBoxLayout, QWidget)

from .. import platforms
from ..notifications import (CARD_MAX_HEIGHT, TOAST_DURATION_MS,
                             notification_heading)

REPLY_CARD_WIDTH = 440
TOAST_CARD_WIDTH = 360
CARD_WIDTH = REPLY_CARD_WIDTH
MARGIN = 24
SPACING = 12
BODY_MAX_HEIGHT = CARD_MAX_HEIGHT - 78
TOAST_MAX_HEIGHT = 140
TOAST_BODY_MAX_HEIGHT = TOAST_MAX_HEIGHT - 62
MAX_TOASTS = 3
MAX_REPLIES = 4
NATIVE_REAPPLY_MS = 1000

REPLY_CARD_STYLE = '''
    QFrame#replyCard {
        background: rgba(24, 30, 42, 245);
        border: 1px solid #3D7BFF;
        border-radius: 12px;
    }
'''

TOAST_CARD_STYLE = '''
    QFrame#toastCard {
        background: rgba(30, 34, 41, 220);
        border: 1px solid rgba(255, 255, 255, 48);
        border-radius: 10px;
    }
'''

TOAST_DOT_COLORS = {
    'session.running': '#3DDC84',
    'session.waiting': '#F5A623',
    'session.paused': '#F5A623',
    'session.draining': '#F5A623',
    'session.ended': '#9AA4B2',
    'auto_online.created': '#3D7BFF',
    'auto_online.switched': '#3D7BFF',
    'auto_online.switch_failed': '#FF5A5F',
    'session.binding_mismatch': '#FF5A5F',
    'authorization.notice': '#F5C451',
}
DEFAULT_TOAST_DOT_COLOR = '#8B95A5'


def toast_dot_color(event: dict[str, Any]) -> str:
    kind = event.get('kind')
    if isinstance(kind, str):
        return TOAST_DOT_COLORS.get(kind, DEFAULT_TOAST_DOT_COLOR)
    return DEFAULT_TOAST_DOT_COLOR


def fit_newest_first(heights: list[int], budget: int, *,
                     keep_newest: bool = True) -> tuple[int, int]:
    """Count the trailing cards that fit, prioritising the newest one."""
    kept = 0
    used = 0
    for height in reversed(heights):
        gap = SPACING if kept else 0
        if kept:
            if used + gap + height > budget:
                break
        elif not keep_newest and height > budget:
            break
        used += gap + height
        kept += 1
    return kept, used


def _configure_native(widget: QWidget, *, reapply: bool = False) -> bool:
    if QApplication.platformName() != 'cocoa':
        return False
    return platforms.configure_notification_window(widget, reapply=reapply)


class PopupCard(QWidget):
    """Frameless non-activating card; persistent for replies, timed for toasts."""

    activated = Signal()
    closed = Signal(object)

    def __init__(self, event: dict[str, Any], *, persistent: bool,
                 parent: QWidget | None = None):
        flags = (Qt.WindowType.FramelessWindowHint |
                 Qt.WindowType.WindowStaysOnTopHint |
                 Qt.WindowType.Tool)
        super().__init__(parent, flags)
        self.notification = dict(event)
        self.persistent = persistent
        self._closed = False
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        always_show = getattr(Qt.WidgetAttribute, 'WA_MacAlwaysShowToolWindow', None)
        if always_show is not None:
            self.setAttribute(always_show, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        if persistent:
            card_width = REPLY_CARD_WIDTH
            card_max_height = CARD_MAX_HEIGHT
            body_max_height = BODY_MAX_HEIGHT
            body_width = card_width - 34
            margins = (14, 12, 10, 12)
            spacing = 8
            title_style = ('color: #dbe7ff; font-weight: 600; font-size: 14px;'
                           'background: transparent;')
            body_style = ('color: #ffffff; font-size: 14px;'
                          'background: transparent;')
            close_size = 22
            close_font = 16
        else:
            card_width = TOAST_CARD_WIDTH
            card_max_height = TOAST_MAX_HEIGHT
            body_max_height = TOAST_BODY_MAX_HEIGHT
            body_width = card_width - 28
            margins = (10, 8, 8, 8)
            spacing = 6
            title_style = ('color: #e6edf7; font-weight: 600; font-size: 12px;'
                           'background: transparent;')
            body_style = ('color: #d8dee8; font-size: 12px;'
                          'background: transparent;')
            close_size = 18
            close_font = 13
        self._body_max_height = body_max_height
        self._body_width = body_width
        self.setFixedWidth(card_width)
        self.setMaximumHeight(card_max_height)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.frame = QFrame(self)
        self.frame.setObjectName('replyCard' if persistent else 'toastCard')
        self.frame.setStyleSheet(REPLY_CARD_STYLE if persistent
                                 else TOAST_CARD_STYLE)
        self.frame.installEventFilter(self)
        outer.addWidget(self.frame)

        layout = QVBoxLayout(self.frame)
        layout.setContentsMargins(*margins)
        layout.setSpacing(spacing)
        header = QHBoxLayout()
        header.setSpacing(spacing)
        self.dot_label: QLabel | None = None
        if not persistent:
            self.dot_label = QLabel('●', self.frame)
            self.dot_label.setStyleSheet(
                f'color: {toast_dot_color(event)}; font-size: 11px;'
                'background: transparent;')
            self.dot_label.setAttribute(
                Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            header.addWidget(self.dot_label, 0,
                             Qt.AlignmentFlag.AlignTop)
        heading = notification_heading(event)
        self.title_label = QLabel(heading, self.frame)
        self.title_label.setStyleSheet(title_style)
        self.title_label.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        if heading:
            header.addWidget(self.title_label, 1)
        else:
            self.title_label.hide()
            header.addStretch(1)
        self.close_button = QPushButton('×', self.frame)
        self.close_button.setFixedSize(close_size, close_size)
        self.close_button.setToolTip('关闭')
        self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_button.setStyleSheet(
            'QPushButton { color: #cfd8e3; background: transparent;'
            f'border: none; font-size: {close_font}px; padding: 0; }}'
            'QPushButton:hover { color: #ffffff; }')
        self.close_button.clicked.connect(self.dismiss)
        header.addWidget(self.close_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(header)

        self.body_area = QScrollArea(self.frame)
        self.body_area.setWidgetResizable(True)
        self.body_area.setFrameShape(QFrame.Shape.NoFrame)
        self.body_area.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body_area.setMaximumHeight(body_max_height)
        self.body_area.setStyleSheet('QScrollArea { background: transparent;'
                                     'border: none; }')
        self.body_area.setAttribute(
            Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.body_area.viewport().setAutoFillBackground(False)
        self.body_area.viewport().installEventFilter(self)
        self.body_label = QLabel(self.body_area)
        self.body_label.setTextFormat(Qt.TextFormat.PlainText)
        self.body_label.setWordWrap(True)
        self.body_label.setText(str(event.get('text') or ''))
        self.body_label.setStyleSheet(body_style)
        self.body_label.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.body_area.setWidget(self.body_label)
        layout.addWidget(self.body_area, 1)
        self._refresh_size()

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.dismiss)
        if not persistent:
            self._timer.start(TOAST_DURATION_MS)
        self._native_timer = QTimer(self)
        self._native_timer.setInterval(NATIVE_REAPPLY_MS)
        self._native_timer.timeout.connect(self._reapply_native)

    def _refresh_size(self) -> None:
        self.body_label.setFixedWidth(self._body_width)
        self.body_label.adjustSize()
        body_height = min(max(self.body_label.sizeHint().height(), 18),
                          self._body_max_height)
        self.body_area.setFixedHeight(body_height)
        self.adjustSize()

    def _reapply_native(self) -> None:
        _configure_native(self, reapply=True)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        _configure_native(self)
        if not self._native_timer.isActive():
            self._native_timer.start()

    def eventFilter(self, obj, event) -> bool:
        if (event.type() == QEvent.Type.MouseButtonPress and
                event.button() == Qt.MouseButton.LeftButton):
            self._activate()
        return super().eventFilter(obj, event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._activate()
        super().mousePressEvent(event)

    def _activate(self) -> None:
        self.activated.emit()

    def dismiss(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._timer.stop()
        self._native_timer.stop()
        self.close()
        self.closed.emit(self)

    def closeEvent(self, event) -> None:
        if not self._closed:
            self._closed = True
            self._timer.stop()
            self._native_timer.stop()
            self.closed.emit(self)
        event.accept()


class PopupManager(QObject):
    """Places reply cards and toasts at the active screen's top-right."""

    activated = Signal()

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self.reply_cards: list[PopupCard] = []
        self.toasts: list[PopupCard] = []
        self._reposition_timer = QTimer(self)
        self._reposition_timer.setInterval(500)
        self._reposition_timer.timeout.connect(self._layout)

    def show_notification(self, event: dict[str, Any]) -> None:
        if not isinstance(event, dict):
            return
        if event.get('category') == 'reply':
            self._show_reply(event)
        else:
            self._show_toast(event)

    def _show_reply(self, event: dict[str, Any]) -> None:
        card = PopupCard(event, persistent=True)
        card.activated.connect(self._on_activated)
        card.closed.connect(self._on_card_closed)
        self.reply_cards.append(card)
        while len(self.reply_cards) > MAX_REPLIES:
            self._drop_card(self.reply_cards[0])
        card.show()
        self._layout()

    def _show_toast(self, event: dict[str, Any]) -> None:
        while len(self.toasts) >= MAX_TOASTS:
            self._drop_card(self.toasts[0])
        card = PopupCard(event, persistent=False)
        card.activated.connect(self._on_activated)
        card.closed.connect(self._on_card_closed)
        self.toasts.append(card)
        card.show()
        self._layout()

    def _on_activated(self) -> None:
        self.activated.emit()

    def _drop_card(self, card: PopupCard) -> None:
        present = False
        if card in self.reply_cards:
            self.reply_cards.remove(card)
            present = True
        if card in self.toasts:
            self.toasts.remove(card)
            present = True
        if not present:
            return
        card.dismiss()
        card.deleteLater()

    def _on_card_closed(self, card: PopupCard) -> None:
        removed = False
        if card in self.reply_cards:
            self.reply_cards.remove(card)
            removed = True
        if card in self.toasts:
            self.toasts.remove(card)
            removed = True
        card.deleteLater()
        if not self.reply_cards and not self.toasts:
            self._reposition_timer.stop()
        elif removed:
            self._layout()

    def _layout(self) -> None:
        if not self.reply_cards and not self.toasts:
            self._reposition_timer.stop()
            return
        screen = QApplication.screenAt(QCursor.pos()) or \
            QApplication.primaryScreen()
        if screen is None:
            return
        geometry = screen.availableGeometry()
        budget = max(geometry.height() - 2 * MARGIN, 0)
        windows = [*self.reply_cards, *self.toasts]
        for window in windows:
            window._refresh_size()
        toast_heights = [card.height() for card in self.toasts]
        reply_budget = budget
        if toast_heights:
            reply_budget -= toast_heights[-1]
            if self.reply_cards:
                reply_budget -= SPACING
        reply_count, reply_used = fit_newest_first(
            [card.height() for card in self.reply_cards],
            max(reply_budget, 0))
        for card in self.reply_cards[:len(self.reply_cards) - reply_count]:
            self._drop_card(card)
        toast_budget = budget - reply_used
        if reply_count and self.toasts:
            toast_budget -= SPACING
        toast_count, _ = fit_newest_first(
            toast_heights, max(toast_budget, 0),
            keep_newest=False)
        for card in self.toasts[:len(self.toasts) - toast_count]:
            self._drop_card(card)
        windows = [*self.reply_cards, *self.toasts]
        if not windows:
            self._reposition_timer.stop()
            return
        y = geometry.y() + MARGIN
        for window in windows:
            x = geometry.x() + geometry.width() - window.width() - MARGIN
            window.move(x, y)
            y += window.height() + SPACING
        if not self._reposition_timer.isActive():
            self._reposition_timer.start()

    def hide_all(self) -> None:
        cards = [*self.reply_cards, *self.toasts]
        self.reply_cards = []
        self.toasts = []
        self._reposition_timer.stop()
        for card in cards:
            card.dismiss()
            card.deleteLater()
