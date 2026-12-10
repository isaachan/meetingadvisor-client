"""Windows executable icon tests: derive a multi-resolution .ico from the logo."""
import importlib.util
import os
import struct
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

try:
    import PySide6  # noqa: F401
    PYSIDE_READY = True
except ImportError:
    PYSIDE_READY = False


def _load_helper():
    path = Path(__file__).resolve().parents[1] / 'windows' / 'make_ico.py'
    spec = importlib.util.spec_from_file_location('make_ico', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@unittest.skipUnless(PYSIDE_READY, 'PySide6 not installed')
class WindowsIconTests(unittest.TestCase):
    def test_builds_multires_ico_from_shared_logo(self):
        helper = _load_helper()
        source = Path(__file__).resolve().parents[2] / 'assets' / 'icon.png'

        data = helper.build_ico(source)

        reserved, image_type, count = struct.unpack_from('<HHH', data, 0)
        self.assertEqual(reserved, 0)
        self.assertEqual(image_type, 1)
        self.assertEqual(count, len(helper.SIZES))

        sizes = []
        for index in range(count):
            width, height, _, _, planes, depth, length, offset = \
                struct.unpack_from('<BBBBHHII', data, 6 + 16 * index)
            sizes.append(256 if width == 0 else width)
            self.assertEqual(width, height)
            self.assertEqual(planes, 1)
            self.assertEqual(depth, 32)
            self.assertEqual(data[offset:offset + 8], b'\x89PNG\r\n\x1a\n')
            self.assertGreater(length, 0)
        self.assertEqual(sizes, list(helper.SIZES))
