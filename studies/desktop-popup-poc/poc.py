"""macOS PoC: can a Qt floating HUD stay visible over fullscreen apps/spaces?

Run with the client venv (PySide6 is installed there). Basic modes:

  ~/code/meetingadvisor-client/.venv/bin/python studies/desktop-popup-poc/poc.py --mode qt
  ~/code/meetingadvisor-client/.venv/bin/python studies/desktop-popup-poc/poc.py --mode qt-tool

Native variants (NSWindow collectionBehavior / level / panel tweaks):

  ... poc.py --mode native --level 25 --stationary
  ... poc.py --mode native --level 25 --stationary --reapply-ms 1000
  ... poc.py --mode native --level 25 --stationary --nonactivating-panel --accessory
  ... poc.py --mode native --level 25 --stationary --no-tool --nonactivating-panel --accessory

Verified on macOS 26.6.2 (2026-12-22): this combination stays visible over a
fullscreen Feishu meeting AND follows Spaces:

  ... poc.py --mode native --level 25 --stationary --nonactivating-panel \
      --accessory --reapply-ms 1000

Without the native tweaks (qt / qt-tool) it follows normal Spaces? No - only
native followed Spaces; qt / qt-tool did not. level 3/25/1000 all failed until
stationary + nonactivating-panel + accessory were added.

Diagnostics: in native mode the script prints an `[poc] diag` line every 2 s with
isVisible / occlusionState (2 = visible) / level / collectionBehavior / styleMask /
hidesOnDeactivate, so the terminal log shows what AppKit thinks while another app
is fullscreen.

Test matrix (each run auto-closes after --seconds, default 120; Esc when focused):
  1. Launch the PoC first, then make another app (飞书会议 / Safari) fullscreen.
  2. Also try the reverse order: fullscreen the other app first, then launch.
  3. Switch Spaces: does the HUD follow you?
  4. Type while the fullscreen app is focused: focus must stay in that app.
"""
import argparse
import ctypes
import sys
from datetime import datetime

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

CAN_JOIN_ALL_SPACES = 1 << 0
STATIONARY = 1 << 4
FULL_SCREEN_AUXILIARY = 1 << 8
NONACTIVATING_PANEL = 1 << 7
OCCLUSION_VISIBLE = 1 << 1
ACCESSORY_POLICY = 1


def _objc_send(msg, restype, argtypes):
    return ctypes.CFUNCTYPE(restype, ctypes.c_void_p, ctypes.c_void_p, *argtypes)(msg)


class ObjC:
    def __init__(self):
        self.lib = ctypes.CDLL('/usr/lib/libobjc.A.dylib')
        self.lib.sel_registerName.argtypes = [ctypes.c_char_p]
        self.lib.sel_registerName.restype = ctypes.c_void_p
        self.lib.objc_getClass.argtypes = [ctypes.c_char_p]
        self.lib.objc_getClass.restype = ctypes.c_void_p
        self.msg = ctypes.cast(self.lib.objc_msgSend, ctypes.c_void_p).value
        self._sel_cache = {}

    def sel(self, name):
        if name not in self._sel_cache:
            self._sel_cache[name] = self.lib.sel_registerName(name.encode())
        return self._sel_cache[name]

    def cls(self, name):
        return self.lib.objc_getClass(name.encode())

    def send_ptr(self, ptr, selector):
        return _objc_send(self.msg, ctypes.c_void_p, [])(ptr, self.sel(selector))

    def send_void(self, ptr, selector):
        _objc_send(self.msg, None, [])(ptr, self.sel(selector))

    def send_void_bool(self, ptr, selector, value):
        _objc_send(self.msg, None, [ctypes.c_bool])(ptr, self.sel(selector), value)

    def send_void_long(self, ptr, selector, value):
        _objc_send(self.msg, None, [ctypes.c_long])(ptr, self.sel(selector), value)

    def send_void_ulong(self, ptr, selector, value):
        _objc_send(self.msg, None, [ctypes.c_ulong])(ptr, self.sel(selector), value)

    def send_ulong(self, ptr, selector):
        return _objc_send(self.msg, ctypes.c_ulong, [])(ptr, self.sel(selector))

    def send_long(self, ptr, selector):
        return _objc_send(self.msg, ctypes.c_long, [])(ptr, self.sel(selector))

    def send_bool(self, ptr, selector):
        return _objc_send(self.msg, ctypes.c_bool, [])(ptr, self.sel(selector))

    def responds(self, ptr, selector):
        return bool(_objc_send(self.msg, ctypes.c_bool, [ctypes.c_void_p])(
            ptr, self.sel('respondsToSelector:'), self.sel(selector)))


class Popup(QWidget):
    def __init__(self, args):
        super().__init__()
        self.args = args
        self.objc = None
        self.ns_window = None

        flags = (Qt.WindowType.FramelessWindowHint
                 | Qt.WindowType.WindowStaysOnTopHint)
        if args.mode in ('qt-tool', 'native') and not args.no_tool:
            flags |= Qt.WindowType.Tool
        self.setWindowFlags(flags)
        if args.mode in ('qt-tool', 'native'):
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
            always = getattr(Qt.WidgetAttribute, 'WA_MacAlwaysShowToolWindow', None)
            if always is not None:
                self.setAttribute(always, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(460, 170)

        self.label = QLabel(self)
        self.label.setWordWrap(True)
        self.label.setStyleSheet(
            'background: rgba(28, 32, 38, 235); color: #ffffff;'
            'border: 1px solid #3D7BFF; border-radius: 12px;'
            'padding: 14px 16px; font-size: 14px;')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.label)
        self._tick()
        QTimer(self, timeout=self._tick).start(1000)
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, self.close)

    def _tick(self):
        now = datetime.now().strftime('%H:%M:%S')
        self.label.setText(
            '会参谋桌面弹窗 PoC\n'
            f'mode={self.args.mode} level={self.args.level} '
            f'tool={not self.args.no_tool} stationary={self.args.stationary}\n'
            f'panel={self.args.nonactivating_panel} accessory={self.args.accessory}\n'
            f'当前时间 {now}（每秒刷新）\n'
            '请切到别的 Space / 全屏会议看是否仍可见')

    def place(self):
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        self.move(geo.right() - self.width() - 24, geo.top() + 24)

    def apply_native(self):
        if sys.platform != 'darwin':
            print('[poc] --mode native is macOS only', flush=True)
            return
        try:
            if self.objc is None:
                self.objc = ObjC()
            objc = self.objc
            view = int(self.winId())
            window = objc.send_ptr(view, 'window')
            if not window:
                print('[poc] could not resolve NSWindow from winId()', flush=True)
                return
            self.ns_window = window

            if self.args.accessory and objc.responds(objc.cls('NSApplication'),
                                                     'sharedApplication'):
                app = objc.send_ptr(objc.cls('NSApplication'), 'sharedApplication')
                if app:
                    objc.send_void_long(app, 'setActivationPolicy:',
                                        ACCESSORY_POLICY)

            if objc.responds(window, 'setHidesOnDeactivate:'):
                objc.send_void_bool(window, 'setHidesOnDeactivate:', False)
            if objc.responds(window, 'setCanHide:'):
                objc.send_void_bool(window, 'setCanHide:', False)
            if self.args.nonactivating_panel and objc.responds(window, 'styleMask'):
                style = objc.send_ulong(window, 'styleMask')
                objc.send_void_ulong(window, 'setStyleMask:',
                                     int(style) | NONACTIVATING_PANEL)

            behavior = CAN_JOIN_ALL_SPACES | FULL_SCREEN_AUXILIARY
            if self.args.stationary:
                behavior |= STATIONARY
            if objc.responds(window, 'setCollectionBehavior:'):
                objc.send_void_ulong(window, 'setCollectionBehavior:', behavior)
            if objc.responds(window, 'setLevel:'):
                objc.send_void_long(window, 'setLevel:', self.args.level)
            if objc.responds(window, 'orderFrontRegardless'):
                objc.send_void(window, 'orderFrontRegardless')
            print('[poc] NSWindow native applied'
                  f' requested_level={self.args.level} behavior={behavior}', flush=True)
        except Exception as exc:  # noqa: BLE001 - PoC reports and keeps window up
            print(f'[poc] native tweak failed: {exc!r}', flush=True)

    def log_diag(self):
        if self.ns_window is None or self.objc is None:
            return
        objc, window = self.objc, self.ns_window
        try:
            visible = objc.send_bool(window, 'isVisible')
            occlusion = objc.send_ulong(window, 'occlusionState')
            level = objc.send_long(window, 'level')
            behavior = objc.send_ulong(window, 'collectionBehavior')
            style = objc.send_ulong(window, 'styleMask')
            hides = objc.send_bool(window, 'hidesOnDeactivate')
            print('[poc] diag'
                  f' visible={visible}'
                  f' occlusion={occlusion}'
                  f' occlusion_visible={bool(occlusion & OCCLUSION_VISIBLE)}'
                  f' level={level} behavior={behavior} style={style}'
                  f' hidesOnDeactivate={hides}', flush=True)
        except Exception as exc:  # noqa: BLE001
            print(f'[poc] diag failed: {exc!r}', flush=True)

    def showEvent(self, event):
        super().showEvent(event)
        if self.args.mode == 'native':
            QTimer.singleShot(0, self.apply_native)
            QTimer.singleShot(500, self.apply_native)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--mode', choices=('qt', 'qt-tool', 'native'),
                        default='native')
    parser.add_argument('--level', type=int, default=3,
                        help='NSWindow level for native mode (3=floating, '
                             '25=status, 1000=screen saver)')
    parser.add_argument('--stationary', action='store_true')
    parser.add_argument('--no-tool', action='store_true',
                        help='do not set Qt.Tool (plain NSWindow instead of NSPanel)')
    parser.add_argument('--nonactivating-panel', action='store_true')
    parser.add_argument('--accessory', action='store_true',
                        help='NSApplication activation policy accessory')
    parser.add_argument('--reapply-ms', type=int, default=0,
                        help='re-apply native tweaks on this interval (0=off)')
    parser.add_argument('--diag-ms', type=int, default=2000,
                        help='native diagnostics print interval (0=off)')
    parser.add_argument('--seconds', type=int, default=120,
                        help='auto-close after N seconds (default 120)')
    args = parser.parse_args()

    app = QApplication(sys.argv[:1])
    window = Popup(args)
    window.place()
    window.show()
    print(f'[poc] mode={args.mode} level={args.level} stationary={args.stationary} '
          f'tool={not args.no_tool} panel={args.nonactivating_panel} '
          f'accessory={args.accessory} seconds={args.seconds}', flush=True)
    if args.mode == 'native':
        if args.reapply_ms > 0:
            timer = QTimer(window, timeout=window.apply_native)
            timer.start(args.reapply_ms)
        if args.diag_ms > 0:
            dtimer = QTimer(window, timeout=window.log_diag)
            dtimer.start(args.diag_ms)
    QTimer.singleShot(args.seconds * 1000, app.quit)
    app.exec()


if __name__ == '__main__':
    main()
