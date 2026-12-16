"""Launch the real bundle's offline smoke mode without touching the user's data."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile


def smoke(app: Path):
    with tempfile.TemporaryDirectory(prefix='meetingadvisor-macos-smoke-') as directory:
        report = Path(directory) / 'report.json'
        result = subprocess.run([str(app.resolve() / 'Contents/MacOS/MeetingAdvisor'),
                                 '--smoke-report', str(report)],
                                env=dict(os.environ, QT_QPA_PLATFORM='offscreen',
                                         GUI_LOG_DIR=str(Path(directory) / 'logs')),
                                capture_output=True, text=True, timeout=45)
        if result.returncode or not report.is_file():
            raise RuntimeError(f'Frozen app failed ({result.returncode}): {result.stderr}')
        value = json.loads(report.read_text())
        if not (value['frozen'] and value['window_visible'] and value['ca_bundle_present']
                and value['portaudio_version'] and value['mute_fixture'] == 'false'
                and set(value.get('permissions', {})) == {'screen', 'microphone', 'accessibility'}
                and 'unavailable' not in value['permissions'].values()
                and value['sck_runtime'] == {'event': 'runtime', 'ok': True}):
            raise RuntimeError(f'Frozen runtime smoke failed: {value}')
        return value


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('app', type=Path)
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    result = smoke(args.app)
    if args.report:
        args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(json.dumps(result, ensure_ascii=False, indent=2))
