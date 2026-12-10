"""gui: organizer GUI client (recorder 的图形分发形态).

DESIGN: gui/DESIGN.md. Core logic modules (config/api/login/sessions)
are Qt-free and headless-testable; app.py + ui/ carry the PySide6 glue.
"""

import importlib
import logging
import sys
import tomllib
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

LOG = logging.getLogger(__name__)


def _version_from_pyproject():
    src_dir = Path(__file__).resolve().parent.parent
    if src_dir.name != 'src':
        return None
    try:
        with (src_dir.parent / 'pyproject.toml').open('rb') as config:
            return tomllib.load(config)['project']['version']
    except (FileNotFoundError, KeyError):
        return None


def _version_from_metadata():
    try:
        return version('gui')
    except PackageNotFoundError:
        return None


def _version_from_dist_info():
    """Scan bundle paths for ``gui-*.dist-info`` directly.

    A frozen PyInstaller onefile extracts the metadata next to ``sys._MEIPASS``
    but ``importlib.metadata`` occasionally fails to discover it there. Reading
    the bundled ``METADATA`` file bypasses that path lookup and keeps automatic
    updates working instead of crashing at import.
    """
    roots = []
    meipass = getattr(sys, '_MEIPASS', None)
    if meipass:
        roots.append(Path(meipass))
    roots.extend(Path(entry) for entry in sys.path if entry)
    for root in roots:
        try:
            candidates = list(root.glob('gui-*.dist-info/METADATA'))
        except OSError:
            continue
        for candidate in candidates:
            try:
                lines = candidate.read_text(encoding='utf-8').splitlines()
            except OSError:
                continue
            for line in lines:
                if line.startswith('Version:'):
                    value = line.partition(':')[2].strip()
                    if value:
                        return value
    return None


def _version_from_build():
    """Fallback baked into the bundle as code by the build scripts."""
    try:
        module = importlib.import_module(f'{__name__}._build_version')
    except ImportError:
        return None
    return getattr(module, 'VERSION', None) or None


def _read_version() -> str:
    for source in (_version_from_pyproject, _version_from_metadata,
                   _version_from_dist_info, _version_from_build):
        value = source()
        if value:
            return value
    LOG.warning('无法确定 gui 版本，回退为 0.0.0')
    return '0.0.0'


__version__ = _read_version()
