"""macOS policy: SCK loopback, mute-gated Feishu mic, Application Support."""
import ctypes
import logging
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from .base import ManualUpdateRequired

LOG = logging.getLogger(__name__)
EXTRACTED_BUNDLE = 'MeetingAdvisor.app'

# NSWindowStyleMaskNonactivatingPanel and NSWindowCollectionBehavior bits.
NONACTIVATING_PANEL = 1 << 7
CAN_JOIN_ALL_SPACES = 1 << 0
MOVE_TO_ACTIVE_SPACE = 1 << 1
STATIONARY = 1 << 4
FULL_SCREEN_AUXILIARY = 1 << 8
STATUS_WINDOW_LEVEL = 25
ACCESSORY_ACTIVATION_POLICY = 1


def popup_collection_behavior(behavior: int) -> int:
    """Compose popup collection behavior, dropping invalid combinations.

    AppKit raises NSInternalInconsistencyException (uncatchable via ctypes)
    when CanJoinAllSpaces and MoveToActiveSpace are both set; Qt already
    puts MoveToActiveSpace on tool windows, so it must be cleared first.
    """
    return ((behavior & ~MOVE_TO_ACTIVE_SPACE) | CAN_JOIN_ALL_SPACES |
            STATIONARY | FULL_SCREEN_AUXILIARY)


class _ObjC:
    def __init__(self):
        self.lib: Any = ctypes.CDLL('/usr/lib/libobjc.A.dylib')
        self.lib.sel_registerName.argtypes = [ctypes.c_char_p]
        self.lib.sel_registerName.restype = ctypes.c_void_p
        self.lib.objc_getClass.argtypes = [ctypes.c_char_p]
        self.lib.objc_getClass.restype = ctypes.c_void_p
        pointer = ctypes.cast(self.lib.objc_msgSend, ctypes.c_void_p).value
        if pointer is None:
            raise OSError('objc_msgSend unavailable')
        self.msg: int = pointer
        self._selectors: dict[str, int] = {}

    def sel(self, name: str) -> int:
        if name not in self._selectors:
            value = self.lib.sel_registerName(name.encode())
            self._selectors[name] = int(value)
        return self._selectors[name]

    def cls(self, name: str) -> int:
        return int(self.lib.objc_getClass(name.encode()))

    def call(self, restype, argtypes, ptr: int, selector: str, *args):
        prototype = ctypes.CFUNCTYPE(
            restype, ctypes.c_void_p, ctypes.c_void_p, *argtypes)
        return prototype(self.msg)(ptr, self.sel(selector), *args)

    def ptr(self, ptr: int, selector: str) -> int:
        return int(self.call(ctypes.c_void_p, [], ptr, selector) or 0)

    def void(self, ptr: int, selector: str) -> None:
        self.call(None, [], ptr, selector)

    def void_bool(self, ptr: int, selector: str, value: bool) -> None:
        self.call(None, [ctypes.c_bool], ptr, selector, value)

    def void_long(self, ptr: int, selector: str, value: int) -> None:
        self.call(None, [ctypes.c_long], ptr, selector, value)

    def void_ulong(self, ptr: int, selector: str, value: int) -> None:
        self.call(None, [ctypes.c_ulong], ptr, selector, value)

    def ulong(self, ptr: int, selector: str) -> int:
        return int(self.call(ctypes.c_ulong, [], ptr, selector))

    def long(self, ptr: int, selector: str) -> int:
        return int(self.call(ctypes.c_long, [], ptr, selector))

    def boolean(self, ptr: int, selector: str) -> bool:
        return bool(self.call(ctypes.c_bool, [], ptr, selector))

    def responds(self, ptr: int, selector: str) -> bool:
        return bool(self.call(ctypes.c_bool, [ctypes.c_void_p], ptr,
                              'respondsToSelector:', self.sel(selector)))


_OBJC: _ObjC | None = None


def _objc() -> _ObjC:
    global _OBJC
    if _OBJC is None:
        _OBJC = _ObjC()
    return _OBJC


def configure_notification_window(widget, *, reapply: bool = False) -> bool:
    """Make a Qt popup float over fullscreen apps without stealing focus.

    Re-applies only window-level properties (values unchanged are skipped);
    the PoC's global Accessory activation policy and repeated
    orderFrontRegardless are deliberately not used.
    """
    if sys.platform != 'darwin':
        return False
    try:
        objc = _objc()
        window = objc.ptr(int(widget.winId()), 'window')
        if not window:
            return False
        first = not bool(getattr(widget, '_desktop_popup_native', False))
        if objc.responds(window, 'styleMask') and \
                objc.responds(window, 'setStyleMask:'):
            style = objc.ulong(window, 'styleMask')
            wanted = style | NONACTIVATING_PANEL
            if wanted != style:
                objc.void_ulong(window, 'setStyleMask:', wanted)
        if objc.responds(window, 'collectionBehavior') and \
                objc.responds(window, 'setCollectionBehavior:'):
            behavior = objc.ulong(window, 'collectionBehavior')
            wanted = popup_collection_behavior(behavior)
            if wanted != behavior:
                objc.void_ulong(window, 'setCollectionBehavior:', wanted)
        if objc.responds(window, 'level') and \
                objc.responds(window, 'setLevel:'):
            if objc.long(window, 'level') != STATUS_WINDOW_LEVEL:
                objc.void_long(window, 'setLevel:', STATUS_WINDOW_LEVEL)
        if objc.responds(window, 'hidesOnDeactivate') and \
                objc.responds(window, 'setHidesOnDeactivate:'):
            if objc.boolean(window, 'hidesOnDeactivate'):
                objc.void_bool(window, 'setHidesOnDeactivate:', False)
        if objc.responds(window, 'canHide') and \
                objc.responds(window, 'setCanHide:'):
            if objc.boolean(window, 'canHide'):
                objc.void_bool(window, 'setCanHide:', False)
        if first and objc.responds(window, 'orderFrontRegardless'):
            objc.void(window, 'orderFrontRegardless')
            try:
                setattr(widget, '_desktop_popup_native', True)
            except Exception:  # noqa: BLE001 - best effort marker
                pass
        return True
    except Exception:  # noqa: BLE001 - popups must never break the client
        LOG.debug('cannot configure macOS notification window', exc_info=True)
        return False


def configure_accessory_application() -> bool:
    """Hide the app from the Dock and Cmd-Tab; keep it in the menu bar only."""
    if sys.platform != 'darwin':
        return False
    try:
        objc = _objc()
        app = objc.ptr(objc.cls('NSApplication'), 'sharedApplication')
        if not app or not objc.responds(app, 'setActivationPolicy:'):
            return False
        objc.void_long(app, 'setActivationPolicy:', ACCESSORY_ACTIVATION_POLICY)
        if not objc.responds(app, 'activationPolicy'):
            return True
        return objc.long(app, 'activationPolicy') == ACCESSORY_ACTIVATION_POLICY
    except Exception:  # noqa: BLE001 - policy is best effort; bundle plist is authoritative
        LOG.debug('cannot set macOS accessory activation policy', exc_info=True)
        return False


def hide_from_taskbar(widget) -> bool:
    return False


def restore_taskbar_presence(widget) -> bool:
    return False


def activate_application() -> None:
    if sys.platform != 'darwin':
        return
    try:
        objc = _objc()
        app = objc.ptr(objc.cls('NSApplication'), 'sharedApplication')
        if app and objc.responds(app, 'activateIgnoringOtherApps:'):
            objc.void_bool(app, 'activateIgnoringOtherApps:', True)
    except Exception:  # noqa: BLE001 - activation is best effort
        LOG.debug('cannot activate macOS application', exc_info=True)


def create_sources(mic_enabled: bool) -> list:
    from recorder.audio.macos_mic import MacFeishuMicSource
    from recorder.audio.sck_capture import SwiftLoopbackSource

    sources: list = [SwiftLoopbackSource('loopback')]
    if mic_enabled:
        sources.append(MacFeishuMicSource('mic'))
    return sources


def capture_root() -> Path:
    return Path.home() / 'Library' / 'Application Support' / 'gui' / 'recorder' / 'audio'


def log_root() -> Path:
    return Path.home() / 'Library' / 'Application Support' / 'gui' / 'logs'


def diagnostics_root() -> Path:
    return Path.home() / 'Library' / 'Application Support' / 'gui' / 'diagnostics'


def notification_root() -> Path:
    return Path.home() / 'Library' / 'Application Support' / 'gui'


def presence_log_root() -> Path:
    return (Path.home() / 'Library' / 'Application Support' / 'LarkShell' /
            'sdk_storage' / 'log' / 'native-pc-sdk')


def update_root() -> Path:
    return Path.home() / 'Library' / 'Application Support' / 'gui' / 'updates'


def minimize_to_tray() -> bool:
    return False


def _locate_bundle(executable):
    path = Path(executable).resolve()
    for parent in path.parents:
        if parent.suffix == '.app':
            return parent
    return None


def _default_spawner(helper, log_path):
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open('a', encoding='utf-8') as log:
        subprocess.Popen(['/bin/sh', str(helper)], stdout=log, stderr=log,
                         start_new_session=True, close_fds=True)


HELPER = """#!/bin/sh
set -eu
pid={pid}
app={app}
archive={archive}
backup={backup}
extracted={extracted}
i=0
while kill -0 "$pid" 2>/dev/null; do
    i=$((i + 1))
    if [ "$i" -ge 600 ]; then
        echo "timed out waiting for app $pid to exit" >&2
        exit 1
    fi
    sleep 0.1
done
rm -rf "$backup"
mv "$app" "$backup"
if ! ditto -x -k "$archive" "$(dirname "$app")"; then
    echo "failed to extract $archive" >&2
    mv "$backup" "$app"
    exit 1
fi
xattr -dr com.apple.quarantine "$extracted" 2>/dev/null || true
if [ "$extracted" != "$app" ]; then
    if ! mv "$extracted" "$app"; then
        echo "failed to rename extracted bundle" >&2
        rm -rf "$extracted"
        mv "$backup" "$app"
        exit 1
    fi
fi
rm -rf "$backup"
open "$app"
"""


class MacInstaller:
    """Handoff helper runs after this process exits and replaces the bundle."""

    def __init__(self, *, executable=None, spawner=None,
                 log_root_fn=None, frozen=None, tmp_dir=None):
        self.executable = Path(executable or sys.executable)
        self._spawner = spawner or _default_spawner
        self._log_root = log_root_fn or log_root
        self._frozen = getattr(sys, 'frozen', False) if frozen is None else frozen
        self._tmp_dir = tmp_dir
        self._helper = None

    def _locate_app(self):
        if not self._frozen:
            raise ManualUpdateRequired('开发模式不支持自动更新，请手动替换应用')
        app = _locate_bundle(self.executable)
        if app is None:
            raise ManualUpdateRequired('无法定位 .app 安装目录，请手动替换应用')
        if 'AppTranslocation' in str(app):
            raise ManualUpdateRequired('应用正在 App Translocation 中运行，请移动到「应用程序」后再试')
        if not os.access(app.parent, os.W_OK):
            raise ManualUpdateRequired('安装目录不可写，请手动替换应用')
        return app

    def prepare(self, archive):
        app = self._locate_app()
        workdir = Path(tempfile.mkdtemp(prefix='meetingadvisor-update-',
                                        dir=self._tmp_dir))
        extracted = app.parent / EXTRACTED_BUNDLE
        backup = app.with_name(app.name + '.bak')
        script = HELPER.format(
            pid=os.getpid(),
            app=shlex.quote(str(app)),
            archive=shlex.quote(str(archive)),
            backup=shlex.quote(str(backup)),
            extracted=shlex.quote(str(extracted)),
        )
        helper = workdir / 'apply-update.sh'
        helper.write_text(script, encoding='utf-8')
        helper.chmod(0o755)
        self._helper = helper
        return helper

    def commit(self):
        if self._helper is None:
            raise ManualUpdateRequired('更新尚未准备完成，请重新下载')
        self._spawner(self._helper, self._log_root() / 'gui.log')
        return 'applied'


def installer():
    return MacInstaller()
