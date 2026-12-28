from pathlib import Path
import plistlib
import struct
import tempfile
import unittest

from tools.check_bundle import ARM64, CRASH_SYMBOL, check, macho


def binary(*, cpu=ARM64, minimum=0x000C0300, library=None, symbol=False, weak=False):
    commands = [struct.pack('<IIIIII', 0x32, 24, 1, minimum, 0x001B0000, 0)]
    if library:
        name = library.encode() + b'\0'
        name += b'\0' * ((-len(name)) % 8)
        commands.append(struct.pack('<IIIIII', 0xC, 24 + len(name), 24, 0, 0, 0) + name)
    table = b''
    if symbol:
        at = 32 + sum(len(command) for command in commands) + 24
        name = b'\0' + CRASH_SYMBOL.encode() + b'\0'
        commands.append(struct.pack('<IIIIII', 2, 24, at, 1, at + 16, len(name)))
        table = struct.pack('<IBBHQ', 1, 1, 0, 0x40 if weak else 0, 0) + name
    header = struct.pack('<IiiIIIII', 0xFEEDFACF, cpu, 0, 2,
                         len(commands), sum(map(len, commands)), 0, 0)
    return header + b''.join(commands) + table


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = Path(self.temp.name) / 'MeetingAdvisorMonterey.app'
        self.contents = self.app / 'Contents'
        (self.contents / 'MacOS').mkdir(parents=True)
        (self.contents / 'Info.plist').write_bytes(plistlib.dumps({
            'LSMinimumSystemVersion': '12.3',
            'CFBundleIdentifier': 'com.nioint.meetingadvisor.monterey',
            'LSUIElement': True}))
        self.executable = self.contents / 'MacOS/app'

    def test_valid_arm64_bundle_and_report(self):
        self.executable.write_bytes(binary(library='/usr/lib/libc++.1.dylib'))
        self.assertEqual(check(self.app)['native_files_checked'], 1)

    def test_release_requires_both_plist_versions_to_match_gui(self):
        self.executable.write_bytes(binary())
        path = self.contents / 'Info.plist'
        info = plistlib.loads(path.read_bytes())
        for key in ('CFBundleShortVersionString', 'CFBundleVersion'):
            with self.assertRaisesRegex(ValueError, key):
                check(self.app, version='0.1.11')
            info[key] = '0.0.0'
            path.write_bytes(plistlib.dumps(info))
            with self.assertRaisesRegex(ValueError, key):
                check(self.app, version='0.1.11')
            info[key] = '0.1.11'
            path.write_bytes(plistlib.dumps(info))
        self.assertEqual(check(self.app, version='0.1.11')['native_files_checked'], 1)

    def test_incompatible_nested_library_is_rejected(self):
        self.executable.write_bytes(binary())
        nested = self.contents / 'Frameworks/PySide6'
        nested.mkdir(parents=True)
        (nested / 'QtCore.abi3.so').write_bytes(binary(minimum=0x001A0000))
        with self.assertRaisesRegex(ValueError, 'QtCore.*unsupported deployment'):
            check(self.app)

    def test_observed_vm_symbol_failure_is_rejected_even_with_low_minos(self):
        self.executable.write_bytes(binary(symbol=True))
        with self.assertRaisesRegex(ValueError, 'missing Monterey libc'):
            check(self.app)

    def test_weak_newer_symbol_is_allowed(self):
        self.executable.write_bytes(binary(symbol=True, weak=True))
        self.assertEqual(check(self.app)['native_files_checked'], 1)

    def test_missing_architecture_external_dependency_and_empty_bundle_fail(self):
        for data, expected in [
            (binary(cpu=0x01000007), 'no arm64'),
            (binary(library='/opt/homebrew/lib/libsomething.dylib'), 'dependency outside'),
            (b'plain data', 'No Mach-O'),
        ]:
            with self.subTest(expected=expected):
                self.executable.write_bytes(data)
                with self.assertRaisesRegex(ValueError, expected):
                    check(self.app)

    def test_universal_file_checks_the_arm64_slice(self):
        intel, arm = binary(cpu=0x01000007, minimum=0x000A0900), binary()
        offset = 48
        data = (struct.pack('>II', 0xCAFEBABE, 2)
                + struct.pack('>IIIII', 0x01000007, 0, offset, len(intel), 0)
                + struct.pack('>IIIII', ARM64, 0, offset + len(intel), len(arm), 0)
                + intel + arm)
        self.executable.write_bytes(data)
        self.assertEqual(len(macho(data)), 2)
        self.assertEqual(check(self.app)['native_files_checked'], 1)

    def test_truncated_commands_are_rejected(self):
        self.executable.write_bytes(binary()[:35])
        with self.assertRaisesRegex(ValueError, 'Truncated'):
            check(self.app)

    def test_bundle_must_hide_dock_icon(self):
        self.executable.write_bytes(binary())
        path = self.contents / 'Info.plist'
        info = plistlib.loads(path.read_bytes())
        for value in (None, False):
            with self.subTest(value=value):
                data = dict(info)
                if value is None:
                    data.pop('LSUIElement', None)
                else:
                    data['LSUIElement'] = value
                path.write_bytes(plistlib.dumps(data))
                with self.assertRaisesRegex(ValueError, 'LSUIElement'):
                    check(self.app)
