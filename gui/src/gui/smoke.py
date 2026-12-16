"""Frozen runtime check with no credentials, network, autostart or audio capture."""
import json
from pathlib import Path
import platform
import subprocess
import sys


def run(report_path):
    import certifi
    from PySide6 import __version__ as qt_binding_version
    from PySide6.QtWidgets import QApplication
    import sounddevice

    # Import the normal entry's dependencies without constructing a Controller.
    from .app import MainWindow
    from .ui.pages import DashboardPage

    app = QApplication.instance() or QApplication([])
    page = DashboardPage()
    page.show()
    app.processEvents()
    report = {
        'macos': platform.mac_ver()[0], 'machine': platform.machine(),
        'python': platform.python_version(), 'pyside6': qt_binding_version,
        'frozen': bool(getattr(sys, 'frozen', False)),
        'window_visible': page.isVisible(), 'window_class': type(page).__name__,
        'entry_class': MainWindow.__name__,
        'portaudio_version': sounddevice.get_portaudio_version(),
        'ca_bundle_present': Path(certifi.where()).is_file(),
    }
    if sys.platform == 'darwin' and getattr(sys, 'frozen', False):
        base = Path(getattr(sys, '_MEIPASS'))
        sck = subprocess.run([str(base / 'sck_capture'), '--check-runtime'],
                             capture_output=True, text=True, timeout=15, check=True)
        report['sck_runtime'] = json.loads(sck.stderr)
        mute = subprocess.run([str(base / 'macos_mute'),
                               '--check-decision', 'false', 'false'],
                              capture_output=True, text=True, timeout=15, check=True)
        report['mute_fixture'] = mute.stdout.strip()
        from .permissions import KINDS, MacPermissions, STATES
        permissions = MacPermissions().snapshot()
        assert set(permissions) == set(KINDS)
        assert all(status in STATES.values() for status in permissions.values()), permissions
        report['permissions'] = permissions
    page.close()
    Path(report_path).write_text(json.dumps(report, ensure_ascii=False, indent=2))
    return 0
