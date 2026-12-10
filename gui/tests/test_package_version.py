import tempfile
import tomllib
import unittest
from importlib.metadata import PackageNotFoundError
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import gui

PYPROJECT = Path(__file__).resolve().parent.parent / 'pyproject.toml'


class PackageVersionTests(unittest.TestCase):
    def test_source_tree_reads_pyproject(self):
        with PYPROJECT.open('rb') as config:
            expected = tomllib.load(config)['project']['version']
        self.assertEqual(gui._version_from_pyproject(), expected)

    def test_metadata_missing_returns_none(self):
        with mock.patch('gui.version', side_effect=PackageNotFoundError('gui')):
            self.assertIsNone(gui._version_from_metadata())

    def test_dist_info_scan_reads_bundled_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            dist = Path(tmp) / 'gui-1.2.3.dist-info'
            dist.mkdir()
            (dist / 'METADATA').write_text(
                'Metadata-Version: 2.1\nName: gui\nVersion: 1.2.3\n',
                encoding='utf-8')
            with mock.patch.object(gui.sys, 'path', [tmp]), \
                    mock.patch.object(gui.sys, '_MEIPASS', tmp, create=True):
                self.assertEqual(gui._version_from_dist_info(), '1.2.3')

    def test_build_version_module_is_used_as_fallback(self):
        module = SimpleNamespace(VERSION='7.8.9')
        with mock.patch('gui.importlib.import_module', return_value=module):
            self.assertEqual(gui._version_from_build(), '7.8.9')

    def test_build_version_missing_returns_none(self):
        with mock.patch('gui.importlib.import_module',
                        side_effect=ImportError('missing')):
            self.assertIsNone(gui._version_from_build())

    def test_chain_prefers_metadata_before_bundle_fallbacks(self):
        with mock.patch('gui._version_from_pyproject', return_value=None), \
                mock.patch('gui._version_from_metadata', return_value='9.9.9'), \
                mock.patch('gui._version_from_dist_info') as dist_info:
            self.assertEqual(gui._read_version(), '9.9.9')
            dist_info.assert_not_called()

    def test_chain_falls_back_to_build_version(self):
        with mock.patch('gui._version_from_pyproject', return_value=None), \
                mock.patch('gui._version_from_metadata', return_value=None), \
                mock.patch('gui._version_from_dist_info', return_value=None), \
                mock.patch('gui._version_from_build', return_value='7.8.9'):
            self.assertEqual(gui._read_version(), '7.8.9')

    def test_chain_never_raises_without_any_source(self):
        with mock.patch('gui._version_from_pyproject', return_value=None), \
                mock.patch('gui._version_from_metadata', return_value=None), \
                mock.patch('gui._version_from_dist_info', return_value=None), \
                mock.patch('gui._version_from_build', return_value=None):
            self.assertEqual(gui._read_version(), '0.0.0')


if __name__ == '__main__':
    unittest.main()
