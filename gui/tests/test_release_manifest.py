"""Prevent releasing incomplete packages or routing Monterey to the standard asset."""
import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest

from gui.update_client import asset_for

spec = importlib.util.spec_from_file_location(
    'release_manifest', Path(__file__).resolve().parents[1] / 'tools/release_manifest.py')
assert spec and spec.loader
manifest_tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(manifest_tool)


class ReleaseManifestTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.names = {
            'windows-x64': 'MeetingAdvisor-windows-x64-v0.1.11.exe',
            'macos-arm64': 'MeetingAdvisor-macos-arm64-v0.1.11.zip',
            'macos-monterey-arm64': 'MeetingAdvisorMonterey-macos-arm64-v0.1.11.zip',
        }
        for key, name in self.names.items():
            (self.root / name).write_bytes(key.encode())

    def generate(self):
        return manifest_tool.generate(self.root, '0.1.11', 'isaachan/meetingadvisor-client')

    def test_three_assets_have_distinct_routes_and_verified_metadata(self):
        result = self.generate()
        self.assertEqual(set(result), {'version', 'assets', 'notes_url'})
        self.assertEqual(result['version'], '0.1.11')
        self.assertEqual(set(result['assets']), set(self.names))
        for key, name in self.names.items():
            asset = result['assets'][key]
            self.assertEqual(asset['name'], name)
            self.assertEqual(asset['size'], len(key.encode()))
            self.assertEqual(asset['sha256'], hashlib.sha256(key.encode()).hexdigest())
            self.assertTrue(asset['url'].endswith(f'/gui-v0.1.11/{name}'))

    def test_missing_any_platform_blocks_release(self):
        for name in self.names.values():
            path = self.root / name
            contents = path.read_bytes()
            path.unlink()
            with self.assertRaisesRegex(ValueError, 'Missing'):
                self.generate()
            path.write_bytes(contents)

    def test_existing_standard_updater_still_selects_standard_macos(self):
        asset = asset_for(self.generate(), platform_name='darwin', machine='arm64')
        self.assertEqual(asset['name'], self.names['macos-arm64'])

    def test_wrong_version_revision_or_unknown_artifact_blocks_release(self):
        for name in ['MeetingAdvisorMonterey-macos-arm64-v0.1.10.zip',
                     'MeetingAdvisorMonterey-macos-arm64-v0.1.11-r2.zip', 'other.zip']:
            path = self.root / name
            path.write_bytes(b'wrong')
            with self.assertRaisesRegex(ValueError, 'Unexpected'):
                self.generate()
            path.unlink()

    def test_duplicate_platform_in_another_directory_blocks_release(self):
        extra = self.root / 'duplicate'
        extra.mkdir()
        (extra / self.names['macos-arm64']).write_bytes(b'duplicate')
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            self.generate()

    def test_empty_artifact_blocks_release(self):
        (self.root / self.names['windows-x64']).write_bytes(b'')
        with self.assertRaisesRegex(ValueError, 'Empty'):
            self.generate()
