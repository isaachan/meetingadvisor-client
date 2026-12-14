"""Launch the actual frozen app using private temporary data and no login/network."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile


def smoke(app: Path):
    app = app.resolve()
    with tempfile.TemporaryDirectory(prefix='meetingadvisor-monterey-smoke-') as directory:
        report = Path(directory) / 'report.json'
        environment = dict(os.environ, MEETINGADVISOR_MONTEREY_DATA_DIR=directory,
                           QT_QPA_PLATFORM='offscreen')
        result = subprocess.run([str(app / 'Contents/MacOS/MeetingAdvisorMonterey'),
                                 '--smoke-report', str(report)], env=environment,
                                capture_output=True, text=True, timeout=45)
        if result.returncode or not report.is_file():
            log = Path(directory) / 'logs/gui.log'
            raise RuntimeError(f'Frozen app failed ({result.returncode}): {result.stderr}\n'
                               + (log.read_text() if log.exists() else 'No Python log was created'))
        value = json.loads(report.read_text())
        assert value['window_visible'] and value['window_title'] == '会参谋 · Monterey'
        assert not value['automatic_update_timer_active']
        assert value['resampled_frames'] == 16000 and value['mute_fixture'] == 'true'
        assert value['ca_bundle_present'] and value['portaudio_version']
        value.pop('data_root', None)
        value['temporary_runtime_data_cleaned'] = True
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
