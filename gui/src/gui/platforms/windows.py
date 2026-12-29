"""Windows policy: process loopback, default mic, LocalAppData, quit on close."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

from .base import InstallError, ManualUpdateRequired

GWL_EXSTYLE = -20
WS_EX_APPWINDOW = 0x00040000
WS_EX_TOOLWINDOW = 0x00000080
SW_HIDE = 0
SW_SHOW = 5


class _WindowsApi:
    def __init__(self):
        import ctypes

        user32 = getattr(ctypes, 'WinDLL')('user32', use_last_error=True)
        if hasattr(user32, 'GetWindowLongPtrW'):
            get = user32.GetWindowLongPtrW
            set_ = user32.SetWindowLongPtrW
            long_ptr = ctypes.c_ssize_t
        else:
            get = user32.GetWindowLongW
            set_ = user32.SetWindowLongW
            long_ptr = ctypes.c_long
        get.argtypes = [ctypes.c_void_p, ctypes.c_int]
        get.restype = long_ptr
        set_.argtypes = [ctypes.c_void_p, ctypes.c_int, long_ptr]
        set_.restype = long_ptr
        show = user32.ShowWindow
        show.argtypes = [ctypes.c_void_p, ctypes.c_int]
        show.restype = ctypes.c_bool
        self.get = get
        self.set_ = set_
        self.show = show

    def get_exstyle(self, hwnd: int) -> int:
        return int(self.get(hwnd, GWL_EXSTYLE))

    def set_exstyle(self, hwnd: int, value: int) -> None:
        self.set_(hwnd, GWL_EXSTYLE, value)

    def hide(self, hwnd: int) -> None:
        self.show(hwnd, SW_HIDE)

    def show_window(self, hwnd: int) -> None:
        self.show(hwnd, SW_SHOW)


_WIN32_API: _WindowsApi | None = None


def _win32() -> _WindowsApi:
    global _WIN32_API
    if _WIN32_API is None:
        _WIN32_API = _WindowsApi()
    return _WIN32_API


def hide_from_taskbar(widget) -> bool:
    """Remove a top-level window from the taskbar and Alt+Tab (tray only)."""
    if sys.platform != 'win32':
        return False
    try:
        hwnd = int(widget.winId())
        if not hwnd:
            return False
        api = _win32()
        style = api.get_exstyle(hwnd)
        wanted = (style & ~WS_EX_APPWINDOW) | WS_EX_TOOLWINDOW
        if wanted != style:
            api.set_exstyle(hwnd, wanted)
        return True
    except Exception:  # noqa: BLE001 - tray presence must never break UI
        return False


def restore_taskbar_presence(widget) -> bool:
    """Give the window back a taskbar button when the tray is unavailable."""
    if sys.platform != 'win32':
        return False
    try:
        hwnd = int(widget.winId())
        if not hwnd:
            return False
        api = _win32()
        style = api.get_exstyle(hwnd)
        wanted = (style & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW
        if wanted != style:
            visible = widget.isVisible()
            if visible:
                api.hide(hwnd)
            api.set_exstyle(hwnd, wanted)
            if visible:
                api.show_window(hwnd)
        return True
    except Exception:  # noqa: BLE001 - fallback must never break closing
        return False


def create_sources(mic_enabled: bool) -> list:
    from recorder.audio.windows_loopback import WindowsLoopbackSource
    from recorder.audio.windows_mic import WindowsMicSource

    sources: list = [WindowsLoopbackSource()]
    if mic_enabled:
        sources.append(WindowsMicSource())
    return sources


def capture_root() -> Path:
    base = os.environ.get('LOCALAPPDATA')
    root = Path(base) if base else Path.home() / 'AppData' / 'Local'
    return root / 'gui' / 'recorder' / 'audio'


def log_root() -> Path:
    base = os.environ.get('LOCALAPPDATA')
    root = Path(base) if base else Path.home() / 'AppData' / 'Local'
    return root / 'gui' / 'logs'


def diagnostics_root() -> Path:
    base = os.environ.get('LOCALAPPDATA')
    root = Path(base) if base else Path.home() / 'AppData' / 'Local'
    return root / 'gui' / 'diagnostics'


def notification_root() -> Path:
    base = os.environ.get('LOCALAPPDATA')
    root = Path(base) if base else Path.home() / 'AppData' / 'Local'
    return root / 'gui'


def presence_log_root():
    local = os.environ.get('LOCALAPPDATA')
    roaming = os.environ.get('APPDATA')
    bases = []
    if local:
        bases.append(Path(local))
    if roaming:
        bases.append(Path(roaming))
    home = Path.home()
    bases.extend([home / 'AppData' / 'Local', home / 'AppData' / 'Roaming'])
    candidates = []
    for base in bases:
        for product in ('LarkShell', 'Feishu', '飞书'):
            candidate = (base / product / 'sdk_storage' / 'log' /
                         'native-pc-sdk')
            if candidate not in candidates:
                candidates.append(candidate)
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[0] if candidates else None


def configure_notification_window(widget, *, reapply: bool = False) -> bool:
    return False


def configure_accessory_application() -> bool:
    return False


def activate_application() -> None:
    return None


def update_root() -> Path:
    base = os.environ.get('LOCALAPPDATA')
    root = Path(base) if base else Path.home() / 'AppData' / 'Local'
    return root / 'gui' / 'updates'


def minimize_to_tray() -> bool:
    return True


def _default_spawner(executable):
    subprocess.Popen([str(executable)], close_fds=True)


class WindowsInstaller:
    """onefile exe can be renamed while running but not overwritten."""

    def __init__(self, *, executable=None, spawner=None, replace=None,
                 frozen=None):
        self.executable = Path(executable or sys.executable)
        self._spawner = spawner or _default_spawner
        self._replace = replace or os.replace
        self._frozen = getattr(sys, 'frozen', False) if frozen is None else frozen

    def prepare(self, archive):
        if not self._frozen:
            raise ManualUpdateRequired('开发模式不支持自动更新，请手动替换程序')
        if not os.access(self.executable.parent, os.W_OK):
            raise ManualUpdateRequired('安装目录不可写，请手动替换程序')
        new = self._sibling('.new')
        shutil.copyfile(archive, new)
        return new

    def commit(self):
        exe = self.executable
        new = self._sibling('.new')
        old = self._sibling('.old')
        if not new.exists():
            raise InstallError('没有待应用的更新，请重新下载')
        try:
            if old.exists():
                old.unlink()
            self._replace(exe, old)
        except OSError as exc:
            new.unlink(missing_ok=True)
            raise InstallError(f'无法备份当前版本：{exc}') from exc
        try:
            self._replace(new, exe)
        except OSError as exc:
            try:
                self._replace(old, exe)
            except OSError as rollback:
                raise InstallError(
                    f'替换失败且回滚失败，请手动把 {old} 改名为 {exe}'
                    f'（{rollback}）') from exc
            raise InstallError(f'无法替换为新版本：{exc}') from exc
        try:
            self._spawner(exe)
        except OSError:
            return 'deferred'
        return 'applied'

    def _sibling(self, suffix):
        return self.executable.with_name(self.executable.name + suffix)


def installer():
    return WindowsInstaller()
