"""Compact Qt views for login, settings, and the single-session monitor."""
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel,
                               QPushButton, QVBoxLayout, QWidget)

from . import connection_action
from ..config import DEFAULT_AUTO_CONNECT, DEFAULT_AUTO_START

# Detector sources that cannot distinguish "not in a meeting" from a failed or
# unavailable reading. Treat their in_meeting value as unknown so a broken mic
# detector does not redden a session whose loopback uplink is working.
UNRELIABLE_PRESENCE_SOURCES = frozenset({'error', 'stale', 'stopped', 'route'})

BASE_STYLE = '''
    QWidget { background: #f7f8fa; color: #263242; font-size: 14px; }
    QLabel { background: transparent; }
    QLineEdit { background: #fff; border: 1px solid #d7dee6;
                border-radius: 8px; padding: 8px; }
    QPushButton { border: 1px solid #d7dee6; border-radius: 8px;
                  background: #fff; padding: 6px 12px; }
    QPushButton:disabled { color: #9ca6b2; background: #f3f5f7; }
'''


class SettingsPage(QWidget):
    saved = Signal(bool, bool, bool)
    logout_clicked = Signal()
    diagnostics_toggled = Signal(bool)
    heard_clicked = Signal()
    export_clicked = Signal()
    permissions_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet(BASE_STYLE)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)
        self.auto_checkbox = QCheckBox('发现会话后自动连接')
        self.auto_checkbox.setChecked(DEFAULT_AUTO_CONNECT)
        layout.addWidget(self.auto_checkbox)
        self.auto_start_checkbox = QCheckBox('开机自动启动')
        self.auto_start_checkbox.setChecked(DEFAULT_AUTO_START)
        layout.addWidget(self.auto_start_checkbox)
        self.pause_notifications_checkbox = QCheckBox('暂停桌面弹出')
        self.pause_notifications_checkbox.setChecked(False)
        layout.addWidget(self.pause_notifications_checkbox)
        self.permissions_button = QPushButton('系统权限…')
        self.permissions_button.clicked.connect(self.permissions_clicked.emit)
        self.permissions_button.setVisible(False)
        layout.addWidget(self.permissions_button)
        layout.addWidget(QLabel('诊断'))
        self.diagnostics_checkbox = QCheckBox('开启诊断模式')
        self.diagnostics_checkbox.toggled.connect(
            self.diagnostics_toggled.emit)
        layout.addWidget(self.diagnostics_checkbox)
        diagnostics_buttons = QHBoxLayout()
        self.heard_button = QPushButton('我能听到对方')
        self.heard_button.clicked.connect(self.heard_clicked.emit)
        diagnostics_buttons.addWidget(self.heard_button)
        self.export_button = QPushButton('导出诊断包…')
        self.export_button.clicked.connect(self.export_clicked.emit)
        diagnostics_buttons.addWidget(self.export_button)
        diagnostics_buttons.addStretch(1)
        layout.addLayout(diagnostics_buttons)
        self.set_diagnostics(enabled=False, has_export=False)
        self.error_label = QLabel('')
        self.error_label.setStyleSheet('color: #c6504b')
        layout.addWidget(self.error_label)
        layout.addStretch(1)
        buttons = QHBoxLayout()
        self.logout_button = QPushButton('退出登录')
        self.logout_button.clicked.connect(self.logout_clicked.emit)
        buttons.addWidget(self.logout_button)
        self.restore_button = QPushButton('恢复默认')
        self.restore_button.clicked.connect(self._restore_defaults)
        buttons.addWidget(self.restore_button)
        buttons.addStretch(1)
        done = QPushButton('完成')
        done.clicked.connect(self._emit_saved)
        buttons.addWidget(done)
        layout.addLayout(buttons)

    def _emit_saved(self):
        self.saved.emit(self.auto_checkbox.isChecked(),
                        self.auto_start_checkbox.isChecked(),
                        self.pause_notifications_checkbox.isChecked())

    def _restore_defaults(self):
        self.auto_checkbox.setChecked(DEFAULT_AUTO_CONNECT)
        self.auto_start_checkbox.setChecked(DEFAULT_AUTO_START)
        self.pause_notifications_checkbox.setChecked(False)
        self.show_error('')

    def set_diagnostics(self, *, enabled, has_export=False):
        self.diagnostics_checkbox.blockSignals(True)
        self.diagnostics_checkbox.setChecked(enabled)
        self.diagnostics_checkbox.blockSignals(False)
        self.heard_button.setEnabled(enabled)
        self.export_button.setEnabled(enabled and has_export)

    def show_error(self, message):
        self.error_label.setText(message)


class SettingsDialog(QDialog):
    """Standalone settings window opened from the tray menu."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle('设置')
        self.setModal(False)
        self.setStyleSheet(BASE_STYLE)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.page = SettingsPage()
        layout.addWidget(self.page)
        self.resize(360, 460)


class LoginPage(QWidget):
    regenerate = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet(BASE_STYLE)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)
        heading = QLabel('用飞书登录')
        heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(heading)
        self.link_label = QLabel('正在获取登录链接…')
        self.link_label.setOpenExternalLinks(True)
        self.link_label.setTextFormat(Qt.TextFormat.RichText)
        self.link_label.setWordWrap(True)
        self.link_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.link_label)
        self.status_label = QLabel('等待授权…')
        self.status_label.setWordWrap(True)
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.status_label)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        refresh = QPushButton('刷新登录链接')
        refresh.clicked.connect(self.regenerate.emit)
        buttons.addWidget(refresh)
        buttons.addStretch(1)
        layout.addLayout(buttons)

    def show_login(self, login_url):
        self.link_label.setText(
            f'<a href="{login_url}">点击此处在浏览器中登录飞书</a>')
        self.set_status('等待授权…')

    def set_status(self, text):
        self.status_label.setText(text)


class BindingConflictDialog(QDialog):
    confirm = Signal()
    cancel = Signal()

    def __init__(self, bound_device, parent=None):
        super().__init__(parent)
        self.setWindowTitle('已绑定另一台电脑')
        self.setModal(False)
        self.setStyleSheet(BASE_STYLE)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)
        name = (bound_device or {}).get('name') or '另一台电脑'
        self.bound_device_name = name
        self.message_label = QLabel(f'该账号已绑定「{name}」。\n是否移除旧电脑并绑定本机？')
        self.message_label.setWordWrap(True)
        self.message_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.message_label)
        self.status_label = QLabel('')
        self.status_label.setWordWrap(True)
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.status_label)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.cancel_button = QPushButton('取消')
        self.cancel_button.clicked.connect(self.cancel.emit)
        buttons.addWidget(self.cancel_button)
        self.confirm_button = QPushButton('移除旧电脑并绑定本机')
        self.confirm_button.clicked.connect(self.confirm.emit)
        buttons.addWidget(self.confirm_button)
        buttons.addStretch(1)
        layout.addLayout(buttons)

    def set_status(self, text):
        self.status_label.setText(text)

    def set_busy(self, busy):
        self.confirm_button.setEnabled(not busy)
        self.cancel_button.setEnabled(not busy)


class StatusOrb(QWidget):
    """Two thin rings around a signal glyph, with an independent mic badge."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(112, 112)
        self.color = '#b7c0ca'
        self.show_mic = False
        self.mic_state = 'unknown'

    def set_state(self, color, *, show_mic=False, mic_state='unknown'):
        self.color = color
        self.show_mic = show_mic
        self.mic_state = mic_state
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        size = min(self.width(), self.height())
        ox = (self.width() - size) / 2
        oy = (self.height() - size) / 2
        center = QPointF(ox + size / 2, oy + size / 2)
        tone = QColor(self.color)
        faint = QColor(tone)
        faint.setAlpha(80)
        painter.setPen(QPen(faint, 1))
        painter.drawEllipse(center, 54, 54)
        faint.setAlpha(22)
        painter.setBrush(faint)
        painter.setPen(QPen(tone, 2))
        painter.drawEllipse(center, 43, 43)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(tone)
        painter.drawEllipse(center, 3, 3)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        pen = QPen(tone, 2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        for radius in (10, 17):
            rect = QRectF(center.x() - radius, center.y() - radius,
                          2 * radius, 2 * radius)
            for angle in (-45, 135):
                painter.drawArc(rect, angle * 16, 90 * 16)
        if self.show_mic:
            scale = size / 140.0

            def x(value):
                return ox + value * scale

            def y(value):
                return oy + value * scale

            painter.setBrush(QColor('white'))
            painter.setPen(QPen(QColor('#dbe3e9'), 1))
            painter.drawEllipse(QRectF(x(91), y(91), 38 * scale, 38 * scale))
            ink = QColor('#263242' if self.mic_state in ('open', 'muted') else '#9ca6b2')
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(ink)
            painter.drawRoundedRect(QRectF(x(106), y(99), 8 * scale, 16 * scale),
                                    4 * scale, 4 * scale)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(ink, max(1.0, 2 * scale)))
            painter.drawArc(QRectF(x(102), y(103), 16 * scale, 19 * scale),
                            180 * 16, 180 * 16)
            painter.drawLine(int(x(110)), int(y(119)), int(x(110)), int(y(124)))
            painter.drawLine(int(x(105)), int(y(124)), int(x(115)), int(y(124)))
            if self.mic_state == 'muted':
                painter.setPen(QPen(QColor('#d8645e'), max(1.5, 3 * scale)))
                painter.drawLine(int(x(99)), int(y(125)), int(x(122)), int(y(96)))
        painter.end()


class DashboardPage(QWidget):
    connect_clicked = Signal(dict)
    disconnect_clicked = Signal()
    visual_state_changed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.session = None
        self.stopped_session_id = ''
        self.auto_connect = DEFAULT_AUTO_CONNECT
        self.capturing = False
        self.connected = False
        self.loopback_up = False
        self.in_meeting = None
        self.offline = False
        self.error = ''
        self._session_scoped_error = False
        self.mic_state = 'unknown'
        # A custom QWidget otherwise lets the native window background show
        # between its children on macOS.
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setObjectName('dashboard')
        self.setStyleSheet('''
            QWidget#dashboard { background: #ffffff; }
            QLabel { background: transparent; color: #63736d; font-size: 13px; }
            QLabel#status { color: #20302c; font-size: 23px; font-weight: 600; }
            QLabel#avatar { background: #edf3f0; border-radius: 12px; font-weight: 600; }
            QWidget#footer { background: transparent; border-top: 1px solid #e1e9e5; }
            QPushButton { background: transparent; color: #20302c; border: 1px solid #d8e3de;
                          border-radius: 8px; padding: 6px 14px; font-size: 13px; }
            QPushButton#settings { border: none; color: #596d65; padding: 6px; }
            QPushButton#settings:hover { background: #edf5f1; }
            QPushButton:hover { background: #edf5f1; }
            QPushButton[primary="true"] { background: #218264; color: white; border: none; }
            QPushButton[primary="true"]:hover { background: #176d52; }
        ''')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 12, 26, 16)
        layout.setSpacing(0)
        header = QHBoxLayout()
        header.setSpacing(8)
        self.avatar = QLabel()
        self.avatar.setObjectName('avatar')
        self.avatar.setFixedSize(24, 24)
        self.identity = QLabel()
        for field in (self.avatar, self.identity):
            field.setTextFormat(Qt.TextFormat.PlainText)
            header.addWidget(field)
        self.avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header.addStretch()
        self.settings_button = QPushButton('设置')
        self.settings_button.setObjectName('settings')
        header.addWidget(self.settings_button)
        layout.addLayout(header)
        layout.addStretch()
        self.orb = StatusOrb()
        layout.addWidget(self.orb, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addSpacing(10)
        self.status_label = QLabel()
        self.status_label.setObjectName('status')
        self.meeting_label = QLabel()
        for field in (self.status_label, self.meeting_label):
            field.setAlignment(Qt.AlignmentFlag.AlignCenter)
            field.setTextFormat(Qt.TextFormat.PlainText)
            layout.addWidget(field)
            layout.addSpacing(5)
        layout.addStretch()
        self.footer = QWidget()
        self.footer.setObjectName('footer')
        self.footer.setFixedHeight(48)
        row = QHBoxLayout(self.footer)
        row.setContentsMargins(0, 12, 0, 0)
        self.detail = QLabel()
        row.addWidget(self.detail)
        row.addStretch()
        self.connect_button = QPushButton()
        self.connect_button.clicked.connect(self._toggle_connection)
        row.addWidget(self.connect_button)
        layout.addWidget(self.footer)
        self.update_sessions({})

    @staticmethod
    def _set_text(field, text, width):
        field.setAccessibleName(text)
        field.setText(field.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, width))

    def set_stopped_session(self, session_id):
        self.stopped_session_id = session_id
        self._render()

    def set_auto_connect(self, enabled):
        self.auto_connect = enabled
        self._render()

    def update_sessions(self, snapshot):
        self.presence_notice = snapshot.get('presence_notice', '')
        name = str((snapshot.get('user') or {}).get('name') or '').strip()
        self.avatar.setText(name[:1])
        self.avatar.setVisible(bool(name))
        self._set_text(self.identity, (name + ' · ' if name else '') + '已登录', 248)
        sessions = snapshot.get('sessions') or []
        previous_id = self.session['session_id'] if self.session else None
        self.session = sessions[0] if len(sessions) == 1 else None
        current_id = self.session['session_id'] if self.session else None
        if current_id != previous_id:
            self.error = ''
            self._session_scoped_error = False
            self.connected = False
            self.loopback_up = False
            self.in_meeting = None
        elif self.session is None and self._session_scoped_error:
            self.error = ''
            self._session_scoped_error = False
        if self.session is not None and self.session.get('phase') != 'running':
            self.connected = False
        if len(sessions) > 1:
            self.error = '发现多个会话，请检查服务状态'
            self._session_scoped_error = True
        self._render()

    def set_offline(self, offline):
        self.offline = offline
        self._render()

    def set_error(self, message, *, session_scoped=False):
        self.error = message
        self._session_scoped_error = bool(message) and session_scoped
        self._render()

    def start_run(self, session):
        self.session = session
        self.capturing = True
        self.presence_notice = ''
        self.connected = False
        self.loopback_up = False
        self.in_meeting = None
        self.mic_state = 'unknown'
        self.error = ''
        self._session_scoped_error = False
        self._render()

    def stop_run(self):
        self.capturing = False
        self.connected = False
        self.loopback_up = False
        self.in_meeting = None
        self.mic_state = 'unknown'
        self._render()

    def update_stats(self, stats):
        if self.session is None or stats.get('session_id') != self.session['session_id']:
            return
        sources = stats.get('sources') or {}
        mic = sources.get('mic') or {}
        mic_capture = mic.get('capture') or {}
        self.mic_state = str(mic_capture.get('state') or 'unknown')
        self.in_meeting = (None if mic_capture.get('source') in UNRELIABLE_PRESENCE_SOURCES
                           else mic_capture.get('in_meeting'))
        # The loopback uplink is the meeting audio and decides whether we are
        # uploading. But on Windows it attaches to the always-running Feishu
        # process and uploads silence when no meeting is active, so connectivity
        # alone must not paint "已上线". Gate the green state on the mute
        # detector's independent "in meeting" signal (a Feishu meeting window).
        # Mic open/mute/uplink fluctuations do not affect it, preserving T10.
        loopback = sources.get('loopback') or {}
        self.loopback_up = (stats.get('state') == 'running' and
                            bool(loopback.get('connected')))
        self.connected = self.loopback_up and self.in_meeting is not False
        if self.connected:
            self.error = ''
            self._session_scoped_error = False
        self._render()

    def _toggle_connection(self):
        if self.capturing:
            self.disconnect_clicked.emit()
        elif self.session is not None:
            self.connect_clicked.emit(self.session)

    def _render(self):
        session = self.session
        stopped = bool(session and session['session_id'] == self.stopped_session_id)
        device_failed = self.mic_state in ('no_device', 'error')
        can_connect = bool(session and session.get('phase') == 'running' and
                           session.get('recorder_command_args') and not self.presence_notice
                           and not self.offline)
        title = ''
        if session is None:
            color, label = '#b7c0ca', '等待飞书会话'
        else:
            parts = [session.get('title') or '', session.get('meeting_no') or '']
            title = ' · '.join(str(part) for part in parts if part)
            color, label = '#b7c0ca', '已断开'
            if session.get('phase') == 'waiting':
                color, label = '#b7c0ca', '等待进入目标会议'
            elif session.get('phase') == 'paused':
                label = '会话已暂停'
            elif session.get('phase') == 'draining':
                label = '会话即将结束'
            elif not self.capturing and self.presence_notice:
                label = '等待进入目标会议'
            elif not self.capturing and can_connect:
                label = '会议已就绪'
            elif self.capturing and device_failed:
                color, label = '#d8645e', '设备不可用'
            elif self.capturing and self.loopback_up and self.in_meeting is False:
                label = '等待开会'
            elif self.capturing and not self.connected:
                color, label = '#407aab', '连接中…'
            if self.connected and not device_failed:
                color, label = '#38a976', '已上线'
            if stopped and self.capturing:
                color, label = '#b7c0ca', '正在停止…'
            elif stopped and session.get('phase') == 'running':
                label = '本次已停止'
        # While capture is healthy the uplinks are the source of truth: a
        # transient advisor poll failure or a stale hint must not paint the
        # orb red ("service unreachable") during a working meeting.
        healthy = (session is not None and self.capturing and
                   self.connected and not device_failed)
        if not healthy:
            if self.offline:
                color, label = '#d8645e', '服务暂时不可达'
            elif self.error:
                color, label = '#d8645e', self.error
        self.orb.set_state(color, show_mic=bool(session and self.capturing),
                           mic_state=self.mic_state)
        self._set_text(self.status_label, label, 350)
        self._set_text(self.meeting_label, title, 350)
        mic = {'muted': '麦克风已静音', 'open': '麦克风已开启',
               'no_device': '麦克风不可用', 'error': '麦克风不可用'}
        if self.capturing:
            detail = mic.get(self.mic_state, '麦克风状态未知')
        elif stopped and self.auto_connect:
            detail = '本次会议不会自动重连'
        elif self.presence_notice:
            detail = self.presence_notice
        else:
            detail = '自动连接已开启' if self.auto_connect else '手动连接'
        self._set_text(self.detail, detail, 350 if self.presence_notice and not self.capturing else 210)
        action = connection_action(capturing=self.capturing,
                                   auto_connect=self.auto_connect, stopped=stopped)
        show_action = bool(action) and (self.capturing or can_connect)
        self.connect_button.setVisible(show_action)
        self.connect_button.setEnabled(show_action)
        self.connect_button.setText(action)
        if self.connect_button.property('primary') != (not self.capturing):
            self.connect_button.setProperty('primary', not self.capturing)
            self.connect_button.style().unpolish(self.connect_button)
            self.connect_button.style().polish(self.connect_button)
        self.visual_state_changed.emit({
            'color': color,
            'label': label,
            'title': title,
            'capturing': self.capturing,
            'stopped': stopped,
            'can_connect': can_connect,
            'auto_connect': self.auto_connect,
        })
