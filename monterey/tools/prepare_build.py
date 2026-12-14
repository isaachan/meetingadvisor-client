"""Generate metadata and notices in the compatibility build directory only."""
from datetime import datetime, timezone
from importlib import metadata
import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tomllib

from monterey_client.paths import REVISION

ROOT = Path(__file__).resolve().parents[2]
COMPAT = ROOT / 'monterey'


def prepare():
    build = COMPAT / 'build'
    version = tomllib.loads((ROOT / 'gui/pyproject.toml').read_text())['project']['version']
    dist = build / 'metadata' / f'gui-{version}.dist-info'
    dist.mkdir(parents=True, exist_ok=True)
    (dist / 'METADATA').write_text(f'Metadata-Version: 2.1\nName: gui\nVersion: {version}\n')
    (dist / 'top_level.txt').write_text('gui\n')
    names = ['PySide6_Essentials', 'shiboken6', 'numpy', 'soxr', 'sounddevice',
             'cffi', 'pycparser', 'truststore', 'certifi', 'websockets']
    licenses = build / 'licenses'
    if licenses.exists():
        shutil.rmtree(licenses)
    licenses.mkdir()
    for name in names:
        package = metadata.distribution(name)
        directory = licenses / name
        directory.mkdir()
        (directory / 'METADATA.txt').write_text(package.read_text('METADATA') or '')
        for entry in package.files or []:
            if any(word in entry.name.lower() for word in ['license', 'copying', 'notice']):
                source = Path(str(package.locate_file(entry)))
                if source.is_file():
                    shutil.copyfile(source, directory / str(entry).replace('/', '__'))
    python_license = Path(sys.base_prefix) / 'Resources/English.lproj/License.rtf'
    if python_license.is_file():
        shutil.copyfile(python_license, licenses / 'Python-License.rtf')
    info = {'version': version, 'revision': REVISION, 'minimum_macos': '12.3', 'architecture': 'arm64',
            'python': platform.python_version(), 'built_at': datetime.now(timezone.utc).isoformat(),
            'source_commit': subprocess.check_output(['git', '-C', str(ROOT), 'rev-parse', 'HEAD'], text=True).strip(),
            'source_dirty': bool(subprocess.check_output(['git', '-C', str(ROOT), 'status', '--porcelain'], text=True).strip()),
            'dependencies': {name: metadata.version(name) for name in names},
            'automatic_updates': False,
            'validation': 'Host build and synthetic tests; Monterey VM and real audio acceptance pending'}
    (build / 'build-info.json').write_text(json.dumps(info, ensure_ascii=False, indent=2))
    return version


if __name__ == '__main__':
    print(prepare())
