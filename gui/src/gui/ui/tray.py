"""System tray / menu-bar presence for the resident client (DESIGN §6.5).

The tray icon carries the connection state (grey/green/red) so the app can
live in the background without a taskbar/Dock window. Left click (single or
double) restores the window; right click pops the menu exposing
open/connect/disconnect/settings/quit.
"""
import sys
import time
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

IDLE_COLOR = '#b7c0ca'
BRAND_COLOR = '#3D7BFF'

ICON_SIZES = (16, 22, 32, 44, 64)
TRAY_RETRY_MS = 5_000
HINT_TEXT = '会参谋已转入后台，点击托盘图标可找回'
WINDOWS_HINT_TEXT = ('会参谋已转入后台，点击通知区域图标可找回'
                     '（若看不到，请点任务栏右下角 ^ 展开）')


def _icon_candidates():
    frozen = getattr(sys, '_MEIPASS', None)
    if frozen:
        yield Path(frozen) / 'assets' / 'icon.png'
    here = Path(__file__).resolve()
    yield here.parents[1] / 'assets' / 'icon.png'          # gui/src/gui/assets
    yield here.parents[4] / 'assets' / 'icon.png'          # repo root assets/


@lru_cache(maxsize=1)
def brand_pixmap():
    """Load the project logo for the window/Dock icon; None when unavailable."""
    for path in _icon_candidates():
        if not path.is_file():
            continue
        pixmap = QPixmap(str(path))
        if not pixmap.isNull():
            return pixmap
    return None


def brand_icon():
    pixmap = brand_pixmap()
    if pixmap is None:
        return tray_icon(BRAND_COLOR)
    return QIcon(pixmap)


def _draw_tile(painter, size):
    """Fallback glyph: rounded blue tile with a white caption bubble."""
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(BRAND_COLOR))
    radius = size * 0.22
    painter.drawRoundedRect(QRectF(0, 0, size, size), radius, radius)
    painter.setBrush(QColor('white'))
    bubble = QRectF(size * 0.22, size * 0.28, size * 0.56, size * 0.40)
    painter.drawRoundedRect(bubble, size * 0.10, size * 0.10)


def _status_pixmap(color, size):
    canvas = QPixmap(size, size)
    canvas.fill(Qt.GlobalColor.transparent)
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    base = brand_pixmap()
    if base is not None:
        scaled = base.scaled(size, size,
                             Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
        painter.drawPixmap(0, 0, scaled)
    else:
        _draw_tile(painter, size)

    radius = max(2.5, size * 0.24)
    center = QPointF(size - radius - size * 0.03,
                     size - radius - size * 0.03)
    painter.setPen(QPen(QColor('white'), max(1.0, size * 0.07)))
    painter.setBrush(QColor(color))
    painter.drawEllipse(center, radius, radius)
    painter.end()
    return canvas


@lru_cache(maxsize=8)
def tray_icon(color):
    """Status icon: brand tile plus a grey/green/red badge."""
    icon = QIcon()
    for size in ICON_SIZES:
        icon.addPixmap(_status_pixmap(color, size))
    return icon


class TrayIcon(QObject):
    """QSystemTrayIcon wrapper with state-aware menu (macOS menu bar extra)."""

    open_requested = Signal()
    connect_requested = Signal()
    disconnect_requested = Signal()
    settings_requested = Signal()
    check_updates_requested = Signal()
    update_requested = Signal()
    about_requested = Signal()
    diagnostics_toggle_requested = Signal(bool)
    heard_requested = Signal()
    export_requested = Signal()
    notification_pause_requested = Signal(bool)
    notification_open_requested = Signal()
    clear_notifications_requested = Signal()
    quit_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.available = QSystemTrayIcon.isSystemTrayAvailable()
        self._color = None
        self.tray = QSystemTrayIcon(self)
        self.tray.setToolTip('会参谋')
        self.tray.setIcon(tray_icon(IDLE_COLOR))

        self.menu = QMenu()
        self.open_action = self.menu.addAction('打开会参谋')
        self.open_action.triggered.connect(lambda: self.open_requested.emit())
        self.connect_action = self.menu.addAction('连接')
        self.connect_action.triggered.connect(
            lambda: self.connect_requested.emit())
        self.disconnect_action = self.menu.addAction('断开')
        self.disconnect_action.triggered.connect(
            lambda: self.disconnect_requested.emit())
        self.menu.addSeparator()
        self.settings_action = self.menu.addAction('设置')
        self.settings_action.triggered.connect(
            lambda: self.settings_requested.emit())
        self.check_update_action = self.menu.addAction('检查更新')
        self.check_update_action.triggered.connect(
            lambda: self.check_updates_requested.emit())
        self.update_action = self.menu.addAction('有新版本')
        self.update_action.setVisible(False)
        self.update_action.triggered.connect(
            lambda: self.update_requested.emit())
        self.about_action = self.menu.addAction('关于')
        self.about_action.triggered.connect(lambda: self.about_requested.emit())
        self.notifications_menu = self.menu.addMenu('最近通知')
        self.pause_action = self.menu.addAction('暂停桌面弹出')
        self.pause_action.setCheckable(True)
        self.pause_action.triggered.connect(
            lambda checked: self.notification_pause_requested.emit(checked))
        self.menu.addSeparator()
        self.diagnostics_action = self.menu.addAction('开启诊断模式')
        self.diagnostics_action.setCheckable(True)
        self.diagnostics_action.triggered.connect(
            lambda checked: self.diagnostics_toggle_requested.emit(checked))
        self.heard_action = self.menu.addAction('我能听到对方')
        self.heard_action.setVisible(False)
        self.heard_action.triggered.connect(lambda: self.heard_requested.emit())
        self.export_action = self.menu.addAction('导出诊断包…')
        self.export_action.setVisible(False)
        self.export_action.triggered.connect(lambda: self.export_requested.emit())
        self.menu.addSeparator()
        self.quit_action = self.menu.addAction('退出')
        self.quit_action.triggered.connect(lambda: self.quit_requested.emit())
        # Do not use setContextMenu(): on macOS it makes the status item pop
        # the menu on left click while still emitting Trigger, so left click
        # both opened the window and showed the menu. Handle every activation
        # reason explicitly instead so left click opens and right click pops
        # the menu consistently on macOS and Windows.
        self.tray.activated.connect(self._on_activated)

        self._retry_timer = QTimer(self)
        self._retry_timer.setInterval(TRAY_RETRY_MS)
        self._retry_timer.timeout.connect(self.ensure_visible)
        self.ensure_visible()
        if not self.tray.isVisible():
            self._retry_timer.start()
        self._notification_entries = []
        self.set_notifications([], paused=False)
        self.set_state(color=IDLE_COLOR, label='未登录')

    def ensure_visible(self):
        """(Re)check the shell and show the icon; True when a tray is live.

        Windows may not expose a notification area yet during early startup
        (or after an Explorer restart). Availability is therefore re-checked
        instead of latched once in ``__init__``; a retry timer keeps trying
        until the icon is actually visible.
        """
        self.available = QSystemTrayIcon.isSystemTrayAvailable()
        if not self.available:
            return False
        if not self.tray.isVisible():
            self.tray.show()
        visible = self.tray.isVisible()
        if visible:
            self._retry_timer.stop()
        return visible

    def _on_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            self.open_requested.emit()
        elif reason == QSystemTrayIcon.ActivationReason.Context:
            self.menu.popup(QCursor.pos())

    def set_state(self, *, color, label, title='', capturing=False,
                  can_connect=False):
        tooltip = f'会参谋 · {title} · {label}' if title else f'会参谋 · {label}'
        self.tray.setToolTip(tooltip)
        if color != self._color:
            self._color = color
            self.tray.setIcon(tray_icon(color))
        self.connect_action.setVisible(not capturing)
        self.connect_action.setEnabled(can_connect and not capturing)
        self.disconnect_action.setVisible(capturing)
        self.disconnect_action.setEnabled(capturing)

    def set_notifications(self, entries, *, paused=False):
        """Refresh the recent-notifications submenu and pause switch."""
        self._notification_entries = list(entries or [])
        self.pause_action.setChecked(bool(paused))
        self.notifications_menu.clear()
        if not self._notification_entries:
            empty = self.notifications_menu.addAction('暂无通知')
            empty.setEnabled(False)
        else:
            for entry in self._notification_entries[:50]:
                action = self.notifications_menu.addAction(
                    self._history_label(entry))
                action.triggered.connect(
                    lambda: self.notification_open_requested.emit())
        self.notifications_menu.addSeparator()
        self.clear_notifications_action = \
            self.notifications_menu.addAction('清空最近通知')
        self.clear_notifications_action.setEnabled(
            bool(self._notification_entries))
        self.clear_notifications_action.triggered.connect(
            lambda: self.clear_notifications_requested.emit())

    @staticmethod
    def _history_label(entry):
        title = entry.get('title') or entry.get('meeting_no') or ''
        text = ' '.join(str(entry.get('text') or '').split())
        if len(text) > 48:
            text = text[:48] + '…'
        created = entry.get('created_at')
        stamp = ''
        if isinstance(created, (int, float)) and created > 0:
            stamp = time.strftime('%H:%M', time.localtime(created))
        return ' · '.join(part for part in (stamp, title, text) if part) or '通知'

    def set_diagnostics(self, *, enabled, has_export=False):
        self.diagnostics_action.setChecked(enabled)
        self.diagnostics_action.setText(
            '关闭诊断模式' if enabled else '开启诊断模式')
        self.heard_action.setVisible(enabled)
        self.export_action.setVisible(has_export)

    def set_update(self, text=None, *, enabled=False, visible=True):
        """Show the state-dependent update action; ``text=None`` hides it."""
        if text is None:
            self.update_action.setVisible(False)
            return
        self.update_action.setText(text)
        self.update_action.setEnabled(enabled)
        self.update_action.setVisible(visible)

    def show_hint(self):
        """One-shot balloon: the window moved to the tray. True when shown."""
        if not self.ensure_visible() or not QSystemTrayIcon.supportsMessages():
            return False
        text = WINDOWS_HINT_TEXT if sys.platform == 'win32' else HINT_TEXT
        self.tray.showMessage('会参谋', text,
                              QSystemTrayIcon.MessageIcon.Information, 4000)
        return True
