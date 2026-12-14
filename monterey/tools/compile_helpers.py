"""Compose the legacy screenshot adapter with the shared mute algorithms."""
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]
COMPAT = ROOT / 'monterey'
TARGET = 'arm64-apple-macosx12.3'


def compose_mute(source: str, adapter: str) -> str:
    start = 'func visualSample() async -> (Bool?, String, Bool) {'
    end = 'func sample() async -> [String: Any] {'
    if source.count(start) != 1 or source.count(end) != 1:
        raise ValueError('Shared mute helper changed: review Monterey adapter before building')
    before, remainder = source.split(start)
    _, after = remainder.split(end)
    return before.replace('import ScreenCaptureKit\n', '') + adapter + '\n' + end + after


def compile_all(output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    shared = ROOT / 'recorder/src/recorder/audio/macos_mute.swift'
    generated = output / 'macos_mute.swift'
    generated.write_text(compose_mute(shared.read_text(), (COMPAT / 'helpers/mute_legacy.swift').read_text()))
    for source, name in [(generated, 'monterey_mute'),
                         (COMPAT / 'helpers/audio_devices.swift', 'monterey_devices')]:
        subprocess.run(['xcrun', 'swiftc', '-O', '-parse-as-library', '-target', TARGET,
                        str(source), '-o', str(output / name)], check=True)
    subprocess.run(['xcrun', 'swiftc', '-O', '-emit-library', '-target', TARGET,
                    str(COMPAT / 'helpers/microphone_permissions.swift'),
                    '-Xlinker', '-install_name', '-Xlinker', '@rpath/libmonterey_permissions.dylib',
                    '-o', str(output / 'libmonterey_permissions.dylib')], check=True)


if __name__ == '__main__':
    compile_all(COMPAT / 'build/helpers')
