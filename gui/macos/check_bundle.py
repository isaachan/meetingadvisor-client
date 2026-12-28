"""Check the actual arm64 bundle, including nested Python/Qt native libraries."""
import argparse
import json
from pathlib import Path
import plistlib
import struct

ARM64 = 0x0100000C
MINIMUM = (15, 0, 0)
# Observed launch failure on macOS 15.8.3. A weak import remains permissible.
UNAVAILABLE_LIBRARY = '/usr/lib/swift/libswift_DarwinFoundation3.dylib'
MAGICS = {b'\xcf\xfa\xed\xfe': ('<', 32), b'\xce\xfa\xed\xfe': ('<', 28),
          b'\xfe\xed\xfa\xcf': ('>', 32), b'\xfe\xed\xfa\xce': ('>', 28)}
FAT_MAGICS = (b'\xca\xfe\xba\xbe', b'\xca\xfe\xba\xbf')


def macho(data: bytes):
    magic = data[:4]
    if magic in FAT_MAGICS:
        count = struct.unpack_from('>I', data, 4)[0]
        if not 0 < count <= 32:
            raise ValueError('Invalid universal Mach-O slice count')
        result = []
        wide = magic == FAT_MAGICS[1]
        for index in range(count):
            at = 8 + index * (32 if wide else 20)
            offset, size = struct.unpack_from('>QQ' if wide else '>II', data, at + 8)
            if offset + size > len(data) or not size:
                raise ValueError('Truncated universal Mach-O slice')
            result.extend(macho(data[offset:offset + size]))
        if len(result) != count:
            raise ValueError('Invalid Mach-O slice')
        return result
    if magic not in MAGICS:
        return []
    endian, header = MAGICS[magic]
    cpu, _subtype, _kind, count, command_bytes = struct.unpack_from(endian + 'iiIII', data, 4)
    if header + command_bytes > len(data) or count > 10000:
        raise ValueError('Truncated Mach-O commands')
    at, minimum, platform, libraries = header, None, 1, []
    for _index in range(count):
        command, size = struct.unpack_from(endian + 'II', data, at)
        if size < 8 or at + size > header + command_bytes:
            raise ValueError('Invalid Mach-O command size')
        if command == 0x32:
            if size < 24:
                raise ValueError('Invalid LC_BUILD_VERSION')
            platform, value = struct.unpack_from(endian + 'II', data, at + 8)
            minimum = (value >> 16, (value >> 8) & 255, value & 255)
        elif command == 0x24:
            value = struct.unpack_from(endian + 'I', data, at + 8)[0]
            minimum = (value >> 16, (value >> 8) & 255, value & 255)
        elif command in (0xC, 0x80000018, 0x8000001F, 0x20, 0x80000023):
            name_at = struct.unpack_from(endian + 'I', data, at + 8)[0]
            if not 24 <= name_at < size:
                raise ValueError('Invalid dylib name offset')
            path = data[at + name_at:at + size].split(b'\0', 1)[0].decode('utf-8')
            libraries.append({'path': path, 'weak': command == 0x80000018})
        at += size
    return [{'cpu': cpu, 'platform': platform, 'minimum': minimum, 'libraries': libraries}]


def check(app: Path, *, version: str | None = None):
    app = app.resolve()
    info = plistlib.loads((app / 'Contents/Info.plist').read_bytes())
    if info.get('LSMinimumSystemVersion') != '15.0':
        raise ValueError('LSMinimumSystemVersion must be 15.0')
    if info.get('CFBundleIdentifier') != 'com.nioint.meetingadvisor':
        raise ValueError('Unexpected standard bundle identifier')
    if info.get('LSUIElement') is not True:
        raise ValueError('LSUIElement must be true to hide the Dock icon')
    if version is not None:
        for key in ('CFBundleShortVersionString', 'CFBundleVersion'):
            if info.get(key) != version:
                raise ValueError(f'{key} must match GUI version {version}')
    rows, errors, seen = [], [], set()
    for path in sorted(app.rglob('*')):
        if path.is_symlink() and not path.exists():
            errors.append(f'{path.relative_to(app)}: broken symlink')
        if not path.is_file():
            continue
        actual = path.resolve()
        if not actual.is_relative_to(app):
            errors.append(f'{path.relative_to(app)}: symlink leaves bundle')
            continue
        if actual in seen:
            continue
        seen.add(actual)
        with actual.open('rb') as handle:
            prefix = handle.read(4)
            if prefix not in MAGICS and prefix not in FAT_MAGICS:
                continue
            handle.seek(0)
            data = handle.read()
        relative = str(actual.relative_to(app))
        try:
            slices = macho(data)
            arm = [item for item in slices if item['cpu'] == ARM64]
            if not arm:
                errors.append(f'{relative}: no arm64 slice')
            for item in arm:
                minimum = item['minimum']
                if item['platform'] != 1 or minimum is None or minimum > MINIMUM:
                    errors.append(f'{relative}: unsupported deployment target {minimum}')
                for dependency in item['libraries']:
                    library = dependency['path']
                    if library == UNAVAILABLE_LIBRARY and not dependency['weak']:
                        errors.append(f'{relative}: unavailable macOS 15 library: {library}')
                    if library.startswith('/') and not library.startswith(('/usr/lib/', '/System/Library/')):
                        errors.append(f'{relative}: dependency outside bundle: {library}')
            rows.append({'path': relative, 'slices': slices})
        except (ValueError, struct.error) as exc:
            errors.append(f'{relative}: {exc}')
    if not rows:
        errors.append('No Mach-O files found')
    if errors:
        raise ValueError('\n'.join(errors))
    return {'bundle': app.name, 'minimum_macos': '15.0', 'architecture': 'arm64',
            'native_files_checked': len(rows), 'files': rows}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('app', type=Path)
    parser.add_argument('--report', type=Path)
    parser.add_argument('--version', help='Require both plist version fields to match')
    args = parser.parse_args()
    report = check(args.app, version=args.version)
    if args.report:
        args.report.write_text(json.dumps(report, indent=2))
    print(f"Checked {report['native_files_checked']} native files: arm64, macOS <= 15.0")
