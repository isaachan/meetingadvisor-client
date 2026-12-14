"""A separate LaunchAgent; never edits the standard client's login item."""
import plistlib
from pathlib import Path
import sys

from gui.platforms.macos import _locate_bundle

from .paths import BUNDLE_ID


def set_enabled(enabled, *, executable=None, home=None, frozen=None):
    frozen = getattr(sys, 'frozen', False) if frozen is None else frozen
    if not frozen:
        return
    path = Path(home or Path.home()) / 'Library/LaunchAgents' / f'{BUNDLE_ID}.plist'
    if not enabled:
        path.unlink(missing_ok=True)
        return
    bundle = _locate_bundle(executable or sys.executable)
    if bundle is None:
        raise OSError('无法找到兼容版应用路径')
    content = plistlib.dumps({'Label': BUNDLE_ID,
                             'ProgramArguments': ['/usr/bin/open', str(bundle)], 'RunAtLoad': True})
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or path.read_bytes() != content:
        path.write_bytes(content)
