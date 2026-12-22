"""Compose shared GUI and recorder using their existing injection interfaces."""
import json
import logging
from pathlib import Path
import platform
import sys
from typing import cast

from PySide6.QtCore import QLockFile, Signal
from PySide6.QtWidgets import QApplication, QMessageBox

from gui import __version__, config
from gui.app import Controller, MainWindow
from gui.auto_online import LocalMeetingPresence
from gui.capture import CaptureJob
from gui.ui.tray import brand_icon
from gui.update import Updater
from recorder.audio.macos_mic import MacFeishuMicSource
from recorder.audio.macos_mute import MacFeishuMuteDetector
from recorder.audio.sources import AudioSource

from . import startup
from .devices import NativeInventory, PreparationError, selection, validate_route
from .loopback import VirtualLoopbackSource
from .paths import REVISION, data_root, helper_path
from .permissions import MicrophonePermission
from .preparation import PreparationDialog

LOG = logging.getLogger(__name__)


class ManualUpdater(Updater):
    """Retain server minimum-version enforcement, with no standard-release fetch."""
    def __init__(self, store, parent=None):
        super().__init__(store, __version__, fetch_manifest=lambda **_kw: {}, parent=parent)

    def download_now(self, decision, *, opener=None):
        raise RuntimeError('兼容测试版请使用经过验证的 Monterey 安装包更新')

    def commit(self):
        raise RuntimeError('兼容测试版不安装正式版更新')


class HealthGatedDetector(MacFeishuMuteDetector):
    def __init__(self, loopback):
        super().__init__(binary=helper_path('monterey_mute'))
        self.loopback = loopback

    def get_state(self):
        state = super().get_state()
        if self.loopback.stats().get('state') != 'open':
            state.update(known=False, muted=None, detail='等待音频路由恢复', source='route')
        return state


class PhysicalMicBackend:
    def __init__(self, readiness):
        self.readiness = readiness

    def open(self, callback):
        import sounddevice as sd
        name = self.readiness().microphone['name']
        devices = cast(list[dict], sd.query_devices())
        matches = [i for i, d in enumerate(devices)
                   if d['name'] == name and d['max_input_channels'] > 0]
        if len(matches) != 1:
            raise PreparationError('真实麦克风不可用或名称重复，请检查默认输入设备')
        return sd.RawInputStream(device=matches[0], samplerate=16000, channels=1,
                                 dtype='float32', blocksize=480, callback=callback)


class MontereyCaptureJob(CaptureJob):
    def stats(self):
        stats = super().stats()
        loopback = stats['sources'].get('loopback', {})
        capture = loopback.get('capture', {})
        if capture.get('state') in ('error', 'paused', 'stopped'):
            # An open WebSocket does not mean the virtual device is delivering audio.
            loopback['connected'] = False
            mic_capture = stats['sources'].get('mic', {}).get('capture')
            if mic_capture is not None:
                mic_capture.update(state='error', detail=capture.get('detail', '音频路由不可用'))
        return stats


def make_job_factory(store, inventory):
    def readiness():
        return validate_route(inventory(), selection(store))

    def factory(args, out_root):
        readiness()
        loopback = VirtualLoopbackSource(readiness)
        sources: list[AudioSource] = [loopback]
        if args.get('mic'):
            sources.append(MacFeishuMicSource(
                detector=HealthGatedDetector(loopback), backend=PhysicalMicBackend(readiness)))
        return MontereyCaptureJob(args, out_root=out_root, sources=sources)
    return factory


class MontereyController(Controller):
    preparation_required = Signal(str)

    def __init__(self, store, *, inventory=None, microphone=None, **kwargs):
        self.microphone = microphone or MicrophonePermission()
        self.inventory = inventory or NativeInventory(microphone=self.microphone)
        kwargs.setdefault('job_factory', make_job_factory(store, self.inventory))
        kwargs.setdefault('capture_out_root', data_root() / 'recorder/audio')
        kwargs.setdefault('diagnostics_root', data_root() / 'diagnostics')
        kwargs.setdefault('log_dir', data_root() / 'logs')
        kwargs.setdefault('notifications_root', data_root())
        kwargs.setdefault('local_presence', LocalMeetingPresence(detector_factory=lambda:
            MacFeishuMuteDetector(binary=helper_path('monterey_mute'))))
        super().__init__(store, **kwargs)

    def do_start_capture(self, session_item):
        if (self.quitting or self.state == 'update_required' or self.capturing
                or session_item.get('phase') != 'running'
                or not isinstance(session_item.get('recorder_command_args'), dict)
                or not session_item['recorder_command_args'].get('session')):
            return None
        try:
            validate_route(self.inventory(), selection(self.store))
            return super().do_start_capture(session_item)
        except Exception as exc:
            LOG.warning('capture preparation rejected: %s', exc)
            self.job = None
            self.capture_finished.emit({'error': str(exc), 'exit_code': 3})
            self.preparation_required.emit(str(exc))
            return None


class MontereyWindow(MainWindow):
    def __init__(self, controller):
        super().__init__(controller, updater=ManualUpdater(controller.store))
        self.setWindowTitle('会参谋 · Monterey')
        self._update_timer.stop()
        self._last_preparation_error = None
        self._required_notice = None
        self.preparation = PreparationDialog(controller.store, controller.inventory, self,
                                             microphone=controller.microphone)
        self.preparation.prepared.connect(self._prepared)
        action = self.tray.menu.addAction('采集准备…')
        self.tray.menu.insertAction(self.tray.settings_action, action)
        action.triggered.connect(self._open_preparation)
        controller.preparation_required.connect(self._preparation_required)
        self._sync_tray_update()

    def _open_preparation(self):
        self.preparation.show()
        self.preparation.raise_()
        self.preparation.activateWindow()
        self.preparation.inspect()

    def _preparation_required(self, message):
        self.dashboard_page.set_error(message)
        if self._last_preparation_error != message:
            self._last_preparation_error = message
            self._open_preparation()

    def _prepared(self):
        self._last_preparation_error = None
        self.controller._auto_attempted_session_id = None
        if self.controller.state == 'listing':
            self._poll_sessions()

    def _check_updates(self, manual=False):
        if manual:
            QMessageBox.information(self, 'Monterey 兼容版更新',
                                    '当前为独立兼容测试版，请通过 Monterey 安装包更新。')

    def _sync_tray_update(self):
        self.tray.check_update_action.setText('兼容版更新说明')
        self.tray.check_update_action.setEnabled(True)
        required = self.controller.state == 'update_required'
        self.tray.set_update('需要兼容版更新' if required else None, enabled=required)

    def _on_update_action(self):
        if self.controller.state == 'update_required':
            self._show_forced_dialog()
        else:
            self._check_updates(manual=True)

    def _on_update_required(self, info):
        self.updater.note_server_min_supported(info.get('min_supported'))
        self._sync_tray_update()
        self._maybe_show_forced_dialog()

    def _show_forced_dialog(self, *, can_download=None):
        if self._required_notice is not None:
            self._required_notice.raise_()
            return
        self._required_notice = QMessageBox(self)
        self._required_notice.setWindowTitle('需要更新 Monterey 兼容版')
        self._required_notice.setText('服务器要求更新客户端，请联系维护者获取 Monterey 兼容安装包。')
        self._required_notice.setInformativeText('为保护系统兼容性，本客户端不会下载普通 macOS 安装包。')
        self._required_notice.setStandardButtons(QMessageBox.StandardButton.Close)
        self._required_notice.finished.connect(self._clear_required_notice)
        self._required_notice.show()

    def _clear_required_notice(self, _result):
        self._required_notice = None

    def _show_about(self):
        QMessageBox.about(self, '关于会参谋',
                          f'会参谋 {__version__} · Monterey r{REVISION}\n最低 macOS 12.3（arm64）')

    def _save_server(self, url, auto_connect, auto_start, notifications_paused=False):
        try:
            value = config.normalize_server_url(url)
            if self.controller.capturing and value != self.controller.server_url:
                raise ValueError('请先断开连接，再更改服务器')
            startup.set_enabled(auto_start)
            config.save_auto_start(self.controller.store, auto_start)
            config.save_auto_connect(self.controller.store, auto_connect)
            self.controller.do_set_notifications_paused(notifications_paused)
            self.dashboard_page.set_auto_connect(auto_connect)
            if auto_connect:
                self.controller._auto_attempted_session_id = None
            self.controller.do_save_server(value)
        except (OSError, ValueError) as exc:
            self.settings_page.show_error(str(exc))

    def _prepare_exit(self):
        self.preparation.close()
        if self._required_notice is not None:
            self._required_notice.close()
        super()._prepare_exit()


def run(*, smoke_report=None):
    root = data_root()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    from gui.logging_setup import setup_logging
    setup_logging(root / 'logs')
    app = QApplication(sys.argv[:1])
    app.setApplicationName('会参谋 · Monterey')
    app.setWindowIcon(brand_icon())
    if smoke_report is None and platform.mac_ver()[0].split('.')[0] != '12':
        QMessageBox.warning(None, 'Monterey 兼容版', '此兼容版用于 macOS 12 Monterey，请在该系统上运行。')
        return 2
    lock = QLockFile(str(root / 'instance.lock'))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        if smoke_report is None:
            QMessageBox.information(None, '会参谋 · Monterey', '兼容版已经运行，请从菜单栏打开。')
        return 2
    store = config.FileConfigStore(root)
    config.upgrade_obsolete_default_url(store)
    controller = MontereyController(store)
    window = MontereyWindow(controller)
    window.show()
    if smoke_report is not None:
        app.processEvents()
        import PySide6
        import certifi
        import numpy as np
        import sounddevice as sd
        import subprocess
        from .loopback import Converter
        converter = Converter(48000, 2)
        pcm = converter.convert(np.zeros((48000, 2), dtype=np.float32).tobytes()) + converter.finish()
        assert len(pcm) // 4 == 16000, 'Packaged resampler failed'
        assert Path(certifi.where()).is_file(), 'Packaged CA bundle missing'
        native = NativeInventory()()
        assert native['permissions']['microphone'] != 'unavailable', 'Microphone permission library failed'
        mute = subprocess.check_output([str(helper_path('monterey_mute')), '--check-decision',
                                        'true', 'false'], text=True, timeout=5).strip()
        assert mute == 'true', 'Packaged mute helper failed'
        Path(smoke_report).write_text(json.dumps({
            'version': __version__, 'revision': REVISION, 'qt': PySide6.__version__,
            'python': platform.python_version(), 'window_visible': window.isVisible(),
            'window_title': window.windowTitle(), 'data_root': str(root),
            'automatic_update_timer_active': window._update_timer.isActive(),
            'resampled_frames': len(pcm) // 4, 'ca_bundle_present': True,
            'native_inventory_devices': len(native['devices']), 'mute_fixture': mute,
            'microphone_permission': native['permissions']['microphone'],
            'portaudio_version': sd.get_portaudio_version()[1],
        }, ensure_ascii=False, indent=2))
        window._prepare_exit()
        window.tray.tray.hide()
        window.close()
        app.processEvents()
        lock.unlock()
        return 0
    try:
        startup.set_enabled(config.auto_start_enabled(store))
    except OSError:
        LOG.exception('cannot synchronize Monterey login startup')
    # Match the shared GUI's login lifecycle; network operations run off the UI thread.
    controller.run_async(controller.do_boot)
    code = app.exec()
    lock.unlock()
    return code
