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

CARD_WIDTH = 440
MARGIN = 24
SPACING = 12
BODY_MAX_HEIGHT = CARD_MAX_HEIGHT - 78
MAX_TOASTS = 3
MAX_REPLIES = 4
NATIVE_REAPPLY_MS = 1000

CARD_STYLE = '''
    QFrame#card {
        background: rgba(28, 32, 38, 235);
        border: 1px solid #3D7BFF;
        border-radius: 12px;
    }
'''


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
        self.setFixedWidth(CARD_WIDTH)
        self.setMaximumHeight(CARD_MAX_HEIGHT)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.frame = QFrame(self)
        self.frame.setObjectName('card')
        self.frame.setStyleSheet(CARD_STYLE)
        self.frame.installEventFilter(self)
        outer.addWidget(self.frame)

        layout = QVBoxLayout(self.frame)
        layout.setContentsMargins(14, 12, 10, 12)
        layout.setSpacing(8)
        header = QHBoxLayout()
        header.setSpacing(8)
        heading = notification_heading(event)
        self.title_label = QLabel(heading, self.frame)
        self.title_label.setStyleSheet(
            'color: #dbe7ff; font-weight: 600; font-size: 14px;'
            'background: transparent;')
        self.title_label.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        if heading:
            header.addWidget(self.title_label, 1)
        else:
            self.title_label.hide()
            header.addStretch(1)
        self.close_button = QPushButton('×', self.frame)
        self.close_button.setFixedSize(22, 22)
        self.close_button.setToolTip('关闭')
        self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_button.setStyleSheet(
            'QPushButton { color: #cfd8e3; background: transparent;'
            'border: none; font-size: 16px; padding: 0; }'
            'QPushButton:hover { color: #ffffff; }')
        self.close_button.clicked.connect(self.dismiss)
        header.addWidget(self.close_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(header)

        self.body_area = QScrollArea(self.frame)
        self.body_area.setWidgetResizable(True)
        self.body_area.setFrameShape(QFrame.Shape.NoFrame)
        self.body_area.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body_area.setMaximumHeight(BODY_MAX_HEIGHT)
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
        self.body_label.setStyleSheet(
            'color: #ffffff; font-size: 14px; background: transparent;')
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
        self.body_label.setFixedWidth(CARD_WIDTH - 34)
        self.body_label.adjustSize()
        body_height = min(max(self.body_label.sizeHint().height(), 22),
                          BODY_MAX_HEIGHT)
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
        reply_count, reply_used = fit_newest_first(
            [card.height() for card in self.reply_cards], budget)
        for card in self.reply_cards[:len(self.reply_cards) - reply_count]:
            self._drop_card(card)
        toast_budget = budget - reply_used
        if reply_count and self.toasts:
            toast_budget -= SPACING
        toast_count, _ = fit_newest_first(
            [card.height() for card in self.toasts], max(toast_budget, 0),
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
