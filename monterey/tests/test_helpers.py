from pathlib import Path
import subprocess
import unittest

from tools.compile_helpers import COMPAT, ROOT, compose_mute


class HelperTests(unittest.TestCase):
    def test_shared_algorithms_are_kept_and_sck_is_removed(self):
        original = (ROOT / 'recorder/src/recorder/audio/macos_mute.swift').read_text()
        result = compose_mute(original, (COMPAT / 'helpers/mute_legacy.swift').read_text())
        self.assertNotIn('ScreenCaptureKit', result)
        self.assertNotIn('SCScreenshotManager', result)
        for function in ['func accessibilitySample()', 'func reconciledMute(', 'func toolbarMute(',
                         'func sample()', 'struct HelperMain']:
            self.assertIn(function, result)

    def test_changed_shared_source_requires_review(self):
        with self.assertRaises(ValueError):
            compose_mute('func renamed() {}', '')

    def test_compiled_legacy_mute_decisions_and_toolbar(self):
        binary = COMPAT / 'build/helpers/monterey_mute'
        if not binary.exists():
            self.skipTest('compile helpers before native fixtures')
        for inputs, expected in [(('false', 'false'), 'false'), (('true', 'false'), 'true'),
                                 (('false', 'unknown'), 'unknown'),
                                 (('unknown', 'true'), 'true'),
                                 (('false', 'unknown', 'true', 'true'), 'false'),
                                 (('false', 'unknown', 'true', 'false'), 'unknown')]:
            with self.subTest(inputs=inputs):
                result = subprocess.check_output(
                    [str(binary), '--check-decision', *inputs], text=True)
                self.assertEqual(result.strip(), expected)
        for fixture, expected in [('muted', 'true'), ('unmuted', 'false'), ('no-camera', 'unknown'),
                                  ('green-100', 'false'), ('compact-green-75', 'false'),
                                  ('muted-green', 'true'), ('no-camera-green', 'unknown')]:
            with self.subTest(fixture=fixture):
                result = subprocess.check_output([str(binary), '--check-toolbar', fixture], text=True)
                self.assertEqual(result.strip(), expected)
