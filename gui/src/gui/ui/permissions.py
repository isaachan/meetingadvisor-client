"""Visible permission guidance for standard macOS, including background failures."""
from PySide6.QtCore import QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from ..permissions import KINDS, LABELS, all_granted

PANES = {'screen': 'ScreenCapture', 'microphone': 'Microphone', 'accessibility': 'Accessibility'}
STATUS = {'not_determined': '尚未授权', 'restricted': '系统限制，请联系管理员',
          'denied': '未授权', 'granted': '已授权', 'unavailable': '无法检测，请重装客户端后重试'}
USES = {'screen': '接收会议声音并识别飞书麦克风状态',
        'microphone': '在飞书开麦时接收你的声音', 'accessibility': '读取飞书的静音按钮状态'}


class PermissionsDialog(QDialog):
    prepared = Signal()

    def __init__(self, permissions, parent=None):
        super().__init__(parent)
        self.permissions = permissions
        self.snapshot = {}
        self._screen_rejected = False
        self.setWindowTitle('会参谋 · 需要系统授权')
        self.setMinimumWidth(540)
        layout = QVBoxLayout(self)
        self.message = QLabel('请完成以下三项授权后再开始录音。登录状态会保留。')
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        grid = QGridLayout()
        self.labels = {}
        self.requests = {}
        for row, key in enumerate(KINDS):
            label = QLabel()
            self.labels[key] = label
            grid.addWidget(label, row * 2, 0)
            grid.addWidget(QLabel(USES[key]), row * 2 + 1, 0)
            request = QPushButton('请求授权')
            request.clicked.connect(lambda _checked=False, key=key: self.request(key))
            self.requests[key] = request
            grid.addWidget(request, row * 2, 1)
            settings = QPushButton('打开设置')
            settings.clicked.connect(lambda _checked=False, key=key: self.open_settings(key))
            grid.addWidget(settings, row * 2, 2)
        layout.addLayout(grid)
        help_text = QLabel('在系统设置中允许当前使用的「会参谋 / MeetingAdvisor」。\n'
                           '修改录屏或辅助功能权限后，可能需要完全退出并重新打开客户端。')
        help_text.setWordWrap(True)
        layout.addWidget(help_text)
        footer = QHBoxLayout()
        retry = QPushButton('重新检测')
        retry.clicked.connect(self.refresh)
        footer.addWidget(retry)
        self.done_button = QPushButton('完成')
        self.done_button.clicked.connect(self.finish)
        footer.addWidget(self.done_button)
        layout.addLayout(footer)
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.refresh)
        self.finished.connect(self.timer.stop)

    def present(self, snapshot):
        self._screen_rejected = bool(snapshot.get('screen_rejected'))
        self.render(snapshot)
        if not self.isVisible():
            self.show()
            self.raise_()
            self.activateWindow()
        self.timer.start()

    def render(self, snapshot):
        self.snapshot = dict(snapshot)
        if self._screen_rejected:
            self.snapshot['screen'] = 'denied'
            self.message.setText('系统刚刚拒绝了会议声音访问。请在设置中重新允许录屏与系统录音，'
                                 '并完全退出、重新打开客户端。')
        else:
            self.message.setText('请完成以下三项授权后再开始录音。登录状态会保留。')
        for key in KINDS:
            state = self.snapshot.get(key, 'unavailable')
            self.labels[key].setText(f'{LABELS[key]}：{STATUS.get(state, STATUS["unavailable"])}')
            self.requests[key].setEnabled(state not in ('granted', 'unavailable', 'restricted'))
        self.done_button.setEnabled(all_granted(self.snapshot))

    def refresh(self):
        self.render(self.permissions.snapshot())

    def request(self, key):
        self.permissions.request(key)
        self.refresh()

    def open_settings(self, key):
        QDesktopServices.openUrl(QUrl(
            f'x-apple.systempreferences:com.apple.preference.security?Privacy_{PANES[key]}'))

    def finish(self):
        self.refresh()
        if all_granted(self.snapshot):
            self.accept()
            self.prepared.emit()
