"""Audio setup belongs to the Monterey UI only; inventory runs off the UI thread."""
import subprocess
import threading

from PySide6.QtCore import Signal, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QHBoxLayout,
                               QLabel, QPushButton, QVBoxLayout)

from .devices import CONFIRMED, OUTPUT_UID, VIRTUAL_UID, is_virtual, validate_route


class PreparationDialog(QDialog):
    inventory_ready = Signal(dict)
    inventory_failed = Signal(str)
    prepared = Signal()

    def __init__(self, store, inventory, parent=None):
        super().__init__(parent)
        self.store, self.inventory = store, inventory
        self.snapshot = None
        self._busy = False
        self.setWindowTitle('Monterey · 采集准备')
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        instructions = QLabel(
            '1. 安装 BlackHole 2ch。\n'
            '2. 在「音频 MIDI 设置」创建多输出设备，勾选 BlackHole 和扬声器／耳机。'
            '播放设备作为时钟源，其余设备按需开启漂移校正。\n'
            '3. 仅在飞书会议的扬声器设置中选择该多输出设备；系统默认输出保持原扬声器／耳机。'
            '飞书和系统的输入设备均使用真实麦克风。\n'
            '4. 在「安全性与隐私」为本兼容版授权屏幕录制、辅助功能和麦克风。'
            '修改权限后，可能需要退出并重新打开兼容版。')
        instructions.setWordWrap(True)
        layout.addWidget(instructions)
        actions = QHBoxLayout()
        for title, url in [
            ('安装 BlackHole', 'https://existential.audio/blackhole/'),
            ('音频 MIDI 设置', None),
            ('系统权限', 'x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture'),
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
        self.permissions.setEnabled(True)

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
        self.save.setEnabled(True)
        granted = snapshot.get('permissions', {})
        self.status.setText('屏幕录制：{}；辅助功能：{}。选择设备并确认飞书扬声器设置后点击「完成」。'.format(
            '已授权' if granted.get('screen') else '待授权',
            '已授权' if granted.get('accessibility') else '待授权'))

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
            validate_route(self.snapshot, settings)
            # Confirmation is written last, so a failed partial write cannot enable capture.
            self.store.set(CONFIRMED, 'false')
            self.store.set(VIRTUAL_UID, settings[VIRTUAL_UID])
            self.store.set(OUTPUT_UID, settings[OUTPUT_UID])
            self.store.set(CONFIRMED, 'true')
        except Exception as exc:
            self.status.setText(str(exc))
            return
        self.prepared.emit()
        self.accept()
