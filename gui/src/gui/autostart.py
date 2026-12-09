"""Per-user login startup registration for packaged desktop clients."""
import plistlib
import subprocess
import sys
from pathlib import Path

LABEL = 'com.meetingadvisor.gui'
RUN_KEY = r'Software\Microsoft\Windows\CurrentVersion\Run'
RUN_NAME = 'MeetingAdvisor'


def set_enabled(enabled):
    # Never register a development interpreter or mutate login items in tests.
    if not getattr(sys, 'frozen', False):
        return
    if sys.platform == 'darwin':
        _set_macos(enabled, Path(sys.executable), Path.home())
    elif sys.platform == 'win32':
        _set_windows(enabled, sys.executable)


def _set_macos(enabled, executable, home):
    path = home / 'Library' / 'LaunchAgents' / f'{LABEL}.plist'
    if not enabled:
        path.unlink(missing_ok=True)
        return
    from .platforms.macos import _locate_bundle
    bundle = _locate_bundle(executable)
    if bundle is None:
        raise OSError('无法找到应用程序路径')
    content = plistlib.dumps({
        'Label': LABEL,
        'ProgramArguments': ['/usr/bin/open', str(bundle)],
        'RunAtLoad': True,
    })
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or path.read_bytes() != content:
        path.write_bytes(content)


def _set_windows(enabled, executable):
    if sys.platform != 'win32':
        return
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY,
                           0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ,
                              subprocess.list2cmdline([executable]))
        else:
            try:
                winreg.DeleteValue(key, RUN_NAME)
            except FileNotFoundError:
                pass
