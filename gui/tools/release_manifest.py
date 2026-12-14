"""Generate a manifest only when all three packages match the release version."""
import argparse
import hashlib
import json
from pathlib import Path
import re


def generate(directory: Path, version: str, repository: str) -> dict:
    if not re.fullmatch(r'\d+\.\d+\.\d+', version):
        raise ValueError('Release version must be X.Y.Z')
    expected = {
        f'MeetingAdvisor-windows-x64-v{version}.exe': 'windows-x64',
        f'MeetingAdvisor-macos-arm64-v{version}.zip': 'macos-arm64',
        f'MeetingAdvisorMonterey-macos-arm64-v{version}.zip': 'macos-monterey-arm64',
    }
    base = f'https://github.com/{repository}/releases'
    assets = {}
    for path in sorted(directory.rglob('*')):
        if not path.is_file() or path.suffix not in ('.exe', '.zip'):
            continue
        key = expected.get(path.name)
        if key is None:
            raise ValueError(f'Unexpected release artifact: {path.name}')
        if key in assets:
            raise ValueError(f'Duplicate release artifact: {path.name}')
        if not path.stat().st_size:
            raise ValueError(f'Empty release artifact: {path.name}')
        with path.open('rb') as handle:
            digest = hashlib.file_digest(handle, 'sha256').hexdigest()
        assets[key] = {'name': path.name, 'url': f'{base}/download/gui-v{version}/{path.name}',
                       'sha256': digest, 'size': path.stat().st_size}
    missing = set(expected.values()) - assets.keys()
    if missing:
        raise ValueError(f'Missing release artifacts: {sorted(missing)}')
    return {'version': version, 'assets': assets, 'notes_url': f'{base}/tag/gui-v{version}'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('version')
    parser.add_argument('repository')
    args = parser.parse_args()
    manifest = generate(args.directory, args.version, args.repository)
    (args.directory / 'latest.json').write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
