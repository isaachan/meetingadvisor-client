"""Reject packages that reproduce the macOS 15 dyld incident before shipping."""
import importlib.util
from pathlib import Path
import plistlib
import struct
import tempfile
import unittest

spec = importlib.util.spec_from_file_location(
    'macos_bundle_check', Path(__file__).resolve().parents[1] / 'macos/check_bundle.py')
assert spec and spec.loader
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


def binary(*, cpu=0x0100000C, minimum=0x000F0000, library=None, weak=False):
    commands = [struct.pack('<IIIIII', 0x32, 24, 1, minimum, 0x001B0000, 0)]
    if library:
        name = library.encode() + b'\0'
        name += b'\0' * ((-len(name)) % 8)
        commands.append(struct.pack('<IIIIII', 0x80000018 if weak else 0xC,
                                    24 + len(name), 24, 0, 0, 0) + name)
    return (struct.pack('<IiiIIIII', 0xFEEDFACF, cpu, 0, 2,
                        len(commands), sum(map(len, commands)), 0, 0) + b''.join(commands))


class MacBundleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = Path(self.temp.name) / 'MeetingAdvisor.app'
        self.contents = self.app / 'Contents'
        (self.contents / 'MacOS').mkdir(parents=True)
        (self.contents / 'Info.plist').write_bytes(plistlib.dumps({
            'LSMinimumSystemVersion': '15.0',
            'CFBundleIdentifier': 'com.nioint.meetingadvisor',
            'LSUIElement': True}))
        self.executable = self.contents / 'MacOS/MeetingAdvisor'
        self.executable.write_bytes(binary())

    def test_compatible_bundle_deduplicates_framework_symlinks(self):
        (self.contents / 'alias').symlink_to(self.executable)
        self.assertEqual(checker.check(self.app)['native_files_checked'], 1)

    def test_release_requires_both_plist_versions_to_match_gui(self):
        path = self.contents / 'Info.plist'
        info = plistlib.loads(path.read_bytes())
        for key in ('CFBundleShortVersionString', 'CFBundleVersion'):
            with self.assertRaisesRegex(ValueError, key):
                checker.check(self.app, version='0.1.11')
            info[key] = '0.0.0'
            path.write_bytes(plistlib.dumps(info))
            with self.assertRaisesRegex(ValueError, key):
                checker.check(self.app, version='0.1.11')
            info[key] = '0.1.11'
            path.write_bytes(plistlib.dumps(info))
        self.assertEqual(checker.check(self.app, version='0.1.11')['native_files_checked'], 1)

    def test_nested_pyside_binding_cannot_silently_raise_minimum(self):
        path = self.contents / 'Frameworks/PySide6/QtCore.abi3.so'
        path.parent.mkdir(parents=True)
        path.write_bytes(binary(minimum=0x001A0000))
        with self.assertRaisesRegex(ValueError, 'QtCore.*unsupported deployment'):
            checker.check(self.app)

    def test_known_missing_swift_library_is_rejected_even_with_low_minos(self):
        self.executable.write_bytes(binary(library=checker.UNAVAILABLE_LIBRARY))
        with self.assertRaisesRegex(ValueError, 'unavailable macOS 15 library'):
            checker.check(self.app)

    def test_weak_newer_runtime_dependency_is_allowed(self):
        self.executable.write_bytes(binary(library=checker.UNAVAILABLE_LIBRARY, weak=True))
        self.assertEqual(checker.check(self.app)['native_files_checked'], 1)

    def test_external_dependency_missing_architecture_and_truncation_fail(self):
        for data, reason in [(binary(library='/opt/homebrew/lib/libsomething.dylib'), 'outside bundle'),
                             (binary(cpu=0x01000007), 'no arm64'),
                             (binary()[:35], 'Truncated'), (b'plain data', 'No Mach-O')]:
            with self.subTest(reason=reason):
                self.executable.write_bytes(data)
                with self.assertRaisesRegex(ValueError, reason):
                    checker.check(self.app)

    def test_universal_file_checks_arm64_slice(self):
        intel, arm = binary(cpu=0x01000007, minimum=0x000A0900), binary(minimum=0x001A0000)
        data = (struct.pack('>II', 0xCAFEBABE, 2)
                + struct.pack('>IIIII', 0x01000007, 0, 48, len(intel), 0)
                + struct.pack('>IIIII', checker.ARM64, 0, 48 + len(intel), len(arm), 0)
                + intel + arm)
        self.executable.write_bytes(data)
        with self.assertRaisesRegex(ValueError, 'unsupported deployment'):
            checker.check(self.app)

    def test_declared_minimum_and_broken_symlink_are_checked(self):
        broken = self.contents / 'missing'
        broken.symlink_to('nonexistent')
        with self.assertRaisesRegex(ValueError, 'broken symlink'):
            checker.check(self.app)
        broken.unlink()
        (self.contents / 'Info.plist').write_bytes(plistlib.dumps({'LSMinimumSystemVersion': '26.0'}))
        with self.assertRaisesRegex(ValueError, 'LSMinimumSystemVersion'):
            checker.check(self.app)

    def test_bundle_must_hide_dock_icon(self):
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
                    checker.check(self.app)
