"""Audio setup belongs to the Monterey UI only; inventory runs off the UI thread."""
import subprocess
import threading

from PySide6.QtCore import Signal, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QHBoxLayout,
                               QLabel, QPushButton, QVBoxLayout)

from .devices import CONFIRMED, OUTPUT_UID, VIRTUAL_UID, is_virtual, validate_route
from .permissions import MicrophonePermission


class PreparationDialog(QDialog):
    inventory_ready = Signal(dict)
    inventory_failed = Signal(str)
    prepared = Signal()

    def __init__(self, store, inventory, parent=None, *, microphone=None):
        super().__init__(parent)
        self.store, self.inventory = store, inventory
        self.microphone = microphone or MicrophonePermission()
        self.snapshot = None
        self._busy = False
        self._microphone_pending = False
        self._permission_timer = QTimer(self)
        self._permission_timer.setInterval(300)
        self._permission_timer.timeout.connect(self._poll_microphone)
        self.finished.connect(self._permission_timer.stop)
        self.setWindowTitle('Monterey · 采集准备')
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        instructions = QLabel(
            '1. 安装 BlackHole 2ch。\n'
            '2. 在「音频 MIDI 设置」创建多输出设备，勾选 BlackHole 和扬声器／耳机。'
            '播放设备作为时钟源，其余设备按需开启漂移校正。\n'
            '3. 仅在飞书会议的扬声器设置中选择该多输出设备；系统默认输出保持原扬声器／耳机。'
            '飞书和系统的输入设备均使用真实麦克风。\n'
            '4. 点击「请求授权」，在系统弹窗允许麦克风，并授权屏幕录制和辅助功能。'
            '麦克风列表不能手动添加 App；已拒绝时点击「麦克风权限」修改。'
            '修改权限后，可能需要退出并重新打开兼容版。')
        instructions.setWordWrap(True)
        layout.addWidget(instructions)
        actions = QHBoxLayout()
        for title, url in [
            ('安装 BlackHole', 'https://existential.audio/blackhole/'),
            ('音频 MIDI 设置', None),
            ('系统权限', 'x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture'),
            ('麦克风权限', 'x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone'),
        ]:
            button = QPushButton(title)
            if url:
                button.clicked.connect(lambda _checked=False, address=url:
                                       QDesktopServices.openUrl(QUrl(address)))
            else:
                button.clicked.connect(lambda: subprocess.Popen(
                    ['/usr/bin/open', '-b', 'com.apple.audio.AudioMIDISetup']))
            actions.addWidget(button)
        layout.addLayout(actions)
        layout.addWidget(QLabel('虚拟音频设备'))
        self.virtual = QComboBox()
        layout.addWidget(self.virtual)
        layout.addWidget(QLabel('飞书使用的多输出设备'))
        self.output = QComboBox()
        layout.addWidget(self.output)
        self.confirmed = QCheckBox('我已在飞书选择上述多输出设备，并确认能听到会议声音')
        layout.addWidget(self.confirmed)
        self.status = QLabel('点击「重新检测」检查设备与权限')
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        footer = QHBoxLayout()
        self.refresh = QPushButton('重新检测')
        self.permissions = QPushButton('请求授权')
        self.save = QPushButton('完成')
        self.save.setEnabled(False)
        footer.addWidget(self.refresh)
        footer.addWidget(self.permissions)
        footer.addWidget(self.save)
        layout.addLayout(footer)
        self.refresh.clicked.connect(lambda: self.inspect())
        self.permissions.clicked.connect(lambda: self.inspect(request_permissions=True))
        self.save.clicked.connect(self.accept_selection)
        self.virtual.currentIndexChanged.connect(lambda: self.confirmed.setChecked(False))
        self.output.currentIndexChanged.connect(lambda: self.confirmed.setChecked(False))
        self.inventory_ready.connect(self._loaded)
        self.inventory_failed.connect(self._failed)

    def inspect(self, *, request_permissions=False):
        if self._busy:
            return
        if request_permissions:
            # This runs in the App's GUI thread, never in the inventory helper.
            status = self.microphone.request()
            self._microphone_pending = status == 'not_determined'
        if self._microphone_pending:
            self._permission_timer.start()
        self._busy = True
        self.refresh.setEnabled(False)
        self.permissions.setEnabled(False)
        self.save.setEnabled(False)
        self.status.setText('正在检查设备与权限…')

        def worker():
            try:
                self.inventory_ready.emit(self.inventory(request_permissions=request_permissions))
            except Exception as exc:
                self.inventory_failed.emit(str(exc))
        threading.Thread(target=worker, name='monterey-setup', daemon=True).start()

    def _unlock(self):
        self._busy = False
        self.refresh.setEnabled(True)
        self.permissions.setEnabled(not self._microphone_pending)

    def _poll_microphone(self):
        status = self.microphone.status()
        if status != 'not_determined':
            self._microphone_pending = False
            self._permission_timer.stop()
        if self.snapshot is not None:
            self.snapshot.setdefault('permissions', {})['microphone'] = status
            self._update_status()

    def _update_status(self):
        if self.snapshot is None:
            return
        granted = self.snapshot.get('permissions', {})
        microphone = granted.get('microphone', 'unavailable')
        labels = {'granted': '已授权', 'not_determined': '尚未请求',
                  'denied': '已拒绝，请点击「麦克风权限」允许本 App',
                  'restricted': '受系统策略限制，请联系管理员',
                  'unavailable': '无法检查，请重新安装 Monterey 兼容包'}
        mic_label = ('等待系统授权，请在弹窗选择「允许」' if self._microphone_pending
                     else labels.get(microphone, labels['unavailable']))
        self.status.setText('屏幕录制：{}；辅助功能：{}；麦克风：{}。\n{}'.format(
            '已授权' if granted.get('screen') else '待授权',
            '已授权' if granted.get('accessibility') else '待授权', mic_label,
            '选择设备并确认飞书扬声器设置后点击「完成」。' if microphone == 'granted'
            else '麦克风尚未请求时，请点击「请求授权」。'))
        self.permissions.setEnabled(not self._busy and not self._microphone_pending)
        self.save.setEnabled(not self._busy and microphone == 'granted')

    def _loaded(self, snapshot):
        self._unlock()
        self.snapshot = snapshot
        virtual_uid = self.virtual.currentData() or self.store.get(VIRTUAL_UID)
        output_uid = self.output.currentData() or self.store.get(OUTPUT_UID)
        confirmed = self.confirmed.isChecked() or (
            self.store.get(CONFIRMED) == 'true' and virtual_uid == self.store.get(VIRTUAL_UID)
            and output_uid == self.store.get(OUTPUT_UID))
        for combo, predicate, uid in [
            (self.virtual, is_virtual, virtual_uid),
            (self.output, lambda d: bool(d.get('subdevices')) and d.get('outputs', 0) > 0, output_uid),
        ]:
            combo.blockSignals(True)
            combo.clear()
            for device in snapshot['devices']:
                if device.get('alive') and predicate(device):
                    combo.addItem(device['name'], device['uid'])
            index = combo.findData(uid)
            if index >= 0:
                combo.setCurrentIndex(index)
            combo.blockSignals(False)
        self.confirmed.setChecked(bool(confirmed))
        self.snapshot.setdefault('permissions', {})['microphone'] = self.microphone.status()
        self._update_status()

    def _failed(self, message):
        self._unlock()
        self.snapshot = None
        self.status.setText(message)

    def accept_selection(self):
        if self.snapshot is None or self._busy:
            return
        settings = {VIRTUAL_UID: self.virtual.currentData(), OUTPUT_UID: self.output.currentData(),
                    CONFIRMED: 'true' if self.confirmed.isChecked() else 'false'}
        try:
            self.snapshot.setdefault('permissions', {})['microphone'] = self.microphone.status()
            validate_route(self.snapshot, settings)
            # Confirmation is written last, so a failed partial write cannot enable capture.
            self.store.set(CONFIRMED, 'false')
            self.store.set(VIRTUAL_UID, settings[VIRTUAL_UID])
            self.store.set(OUTPUT_UID, settings[OUTPUT_UID])
            self.store.set(CONFIRMED, 'true')
        except Exception as exc:
            self._update_status()
            self.status.setText(str(exc))
            return
        self.prepared.emit()
        self.accept()
