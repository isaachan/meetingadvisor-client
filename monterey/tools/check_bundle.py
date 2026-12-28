"""Inspect Mach-O deployment targets, architectures and dependencies without Xcode."""
import argparse
import json
from pathlib import Path
import plistlib
import struct

ARM64 = 0x0100000C
MINIMUM = (12, 3, 0)
CRASH_SYMBOL = '__ZNSt3__122__libcpp_verbose_abortEPKcz'


def version(value):
    return (value >> 16, (value >> 8) & 255, value & 255)


def macho(data: bytes):
    magic = data[:4]
    if magic in (b'\xca\xfe\xba\xbe', b'\xca\xfe\xba\xbf'):
        count = struct.unpack_from('>I', data, 4)[0]
        if not 0 < count <= 32:
            raise ValueError('Invalid universal Mach-O slice count')
        result = []
        wide = magic == b'\xca\xfe\xba\xbf'
        for index in range(count):
            at = 8 + index * (32 if wide else 20)
            offset, size = struct.unpack_from('>QQ' if wide else '>II', data, at + 8)
            if offset + size > len(data) or not size:
                raise ValueError('Truncated universal Mach-O slice')
            result.extend(macho(data[offset:offset + size]))
        if len(result) != count:
            raise ValueError('Invalid Mach-O slice')
        return result
    formats = {b'\xcf\xfa\xed\xfe': ('<', 32), b'\xce\xfa\xed\xfe': ('<', 28),
               b'\xfe\xed\xfa\xcf': ('>', 32), b'\xfe\xed\xfa\xce': ('>', 28)}
    if magic not in formats:
        return []
    endian, header = formats[magic]
    cpu, _subtype, _filetype, commands, command_bytes = struct.unpack_from(endian + 'iiIII', data, 4)
    if header + command_bytes > len(data) or commands > 10000:
        raise ValueError('Truncated Mach-O commands')
    at, minimum, platform, libraries, symtab = header, None, 1, [], None
    for _index in range(commands):
        command, size = struct.unpack_from(endian + 'II', data, at)
        if size < 8 or at + size > header + command_bytes:
            raise ValueError('Invalid Mach-O command size')
        if command == 0x32:
            if size < 24:
                raise ValueError('Invalid LC_BUILD_VERSION')
            platform, minimum = struct.unpack_from(endian + 'II', data, at + 8)
        elif command == 0x24:
            minimum = struct.unpack_from(endian + 'I', data, at + 8)[0]
        elif command in (0xC, 0x80000018, 0x8000001F, 0x20, 0x80000023):
            name_at = struct.unpack_from(endian + 'I', data, at + 8)[0]
            if not 24 <= name_at < size:
                raise ValueError('Invalid dylib name offset')
            libraries.append(data[at + name_at:at + size].split(b'\0', 1)[0].decode('utf-8'))
        elif command == 0x2:
            symtab = struct.unpack_from(endian + 'IIII', data, at + 8)
        at += size
    forbidden = []
    if symtab is not None:
        symbols_at, count, strings_at, strings_size = symtab
        stride = 16 if header == 32 else 12
        if symbols_at + count * stride > len(data) or strings_at + strings_size > len(data):
            raise ValueError('Truncated Mach-O symbols')
        for index in range(count):
            offset = symbols_at + index * stride
            name_at, kind, _section, desc = struct.unpack_from(endian + 'IBBH', data, offset)
            # Reject the non-weak import which failed on the user's Monterey VM.
            if (kind & 0xE) == 0 and (kind & 1) and not (desc & 0x40):
                if name_at >= strings_size:
                    raise ValueError('Invalid symbol string offset')
                name = data[strings_at + name_at:strings_at + strings_size].split(b'\0', 1)[0]
                if name.decode('utf-8', errors='replace') == CRASH_SYMBOL:
                    forbidden.append(CRASH_SYMBOL)
    return [{'cpu': cpu, 'platform': platform,
             'minimum': version(minimum) if minimum is not None else None,
             'libraries': libraries, 'unsupported_imports': forbidden}]


def check(app: Path, *, version: str | None = None):
    app = app.resolve()
    info = plistlib.loads((app / 'Contents/Info.plist').read_bytes())
    if info.get('LSMinimumSystemVersion') != '12.3':
        raise ValueError('LSMinimumSystemVersion must be 12.3')
    if info.get('CFBundleIdentifier') != 'com.nioint.meetingadvisor.monterey':
        raise ValueError('Compatibility bundle must have its own identifier')
    if info.get('LSUIElement') is not True:
        raise ValueError('LSUIElement must be true to hide the Dock icon')
    if version is not None:
        for key in ('CFBundleShortVersionString', 'CFBundleVersion'):
            if info.get(key) != version:
                raise ValueError(f'{key} must match GUI version {version}')
    rows, errors, seen = [], [], set()
    for path in sorted(app.rglob('*')):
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
            if prefix not in (b'\xca\xfe\xba\xbe', b'\xca\xfe\xba\xbf',
                              b'\xcf\xfa\xed\xfe', b'\xce\xfa\xed\xfe',
                              b'\xfe\xed\xfa\xcf', b'\xfe\xed\xfa\xce'):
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
                if item['unsupported_imports']:
                    errors.append(f'{relative}: imports missing Monterey libc++ symbol')
                for library in item['libraries']:
                    if library.startswith('/') and not library.startswith(('/usr/lib/', '/System/Library/')):
                        errors.append(f'{relative}: dependency outside bundle: {library}')
            rows.append({'path': relative, 'slices': slices})
        except (ValueError, struct.error) as exc:
            errors.append(f'{relative}: {exc}')
    if not rows:
        errors.append('No Mach-O files found')
    if errors:
        raise ValueError('\n'.join(errors))
    return {'bundle': app.name, 'minimum_macos': '12.3', 'architecture': 'arm64',
            'native_files_checked': len(rows), 'files': rows}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('app', type=Path)
    parser.add_argument('--report', type=Path)
    parser.add_argument('--version', help='Require both plist version fields to match')
    args = parser.parse_args()
    report = check(args.app, version=args.version)
    if args.report:
        args.report.write_text(json.dumps(report, indent=2))
    print(f"Checked {report['native_files_checked']} native files: arm64, macOS <= 12.3, dependencies valid")


if __name__ == '__main__':
    main()
