"""Passive diagnostics: capped logs, recovery and privacy-safe ZIP export."""
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest import mock
import zipfile

from gui import config as config_mod
from gui.diagnostics import (MAX_LOG_SEGMENTS, DiagnosticsManager, _CappedJsonl,
                             default_root)
from recorder import diagnostics as recorder_diagnostics


class DiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'diagnostics'
        self.capture_root = Path(self.temp.name) / 'audio'
        self.log_dir = Path(self.temp.name) / 'logs'
        self.store = config_mod.MemoryConfigStore()
        self.addCleanup(recorder_diagnostics.set_sink, None)

    def manager(self, **overrides):
        options = {
            'root': self.root,
            'capture_root': self.capture_root,
            'log_dir': self.log_dir,
            'environment_collector': lambda: {'feishu_apps': [{'version': '8.7.11'}]},
            'clock': lambda: 1_800_000_000.0,
            'stats_interval_s': 60.0,
        }
        options.update(overrides)
        manager = DiagnosticsManager(self.store, **options)
        self.addCleanup(manager.stop)
        return manager

    @staticmethod
    def read_events(directory):
        return [json.loads(line) for line in
                (directory / 'diagnostics.jsonl').read_text().splitlines()]

    def test_start_persists_environment_and_recorder_events(self):
        manager = self.manager()
        directory = manager.start()
        self.assertTrue(config_mod.diagnostics_enabled(self.store))
        self.assertTrue(manager.enabled)
        meta = json.loads((directory / 'meta.json').read_text())
        self.assertEqual(meta['status'], 'active')
        environment = json.loads((directory / 'environment.json').read_text())
        self.assertEqual(environment['feishu_apps'][0]['version'], '8.7.11')

        recorder_diagnostics.emit('source', 'target', apps=[['b', 'n', 1]])
        manager.stop()
        self.assertFalse(config_mod.diagnostics_enabled(self.store))
        self.assertFalse(manager.enabled)
        self.assertEqual(json.loads((directory / 'meta.json').read_text())['status'],
                         'completed')
        events = self.read_events(directory)
        self.assertIn('started', [row['event'] for row in events])
        self.assertIn('target', [row['event'] for row in events])

    def test_marker_and_stats_include_capture_context(self):
        manager = self.manager()
        directory = manager.start()
        manager.capture_started('s-1', mic=True)
        stats = {'state': 'running', 'session_id': 's-1',
                 'sources': {'loopback': {'connected': True}}}
        manager.record_stats(stats)
        manager.record_stats(dict(stats))
        self.assertTrue(manager.mark_heard())
        manager.capture_finished('s-1', {'exit_code': 0, 'sources': {}})
        manager.stop()
        events = self.read_events(directory)
        stats_events = [row for row in events if row['event'] == 'stats']
        self.assertEqual(len(stats_events), 1)
        marker = next(row for row in events if row['event'] == 'heard_remote_audio')
        self.assertEqual(marker['capture_session'], 's-1')
        self.assertEqual(marker['capture_stats']['sources']['loopback']['connected'],
                         True)
        finished = next(row for row in events if row['event'] == 'finished')
        self.assertEqual(finished['exit_code'], 0)

    def test_export_contains_logs_and_capture_events_but_no_wav(self):
        manager = self.manager()
        manager.start()
        manager.capture_started('s-1')
        capture_dir = self.capture_root / 's-1'
        capture_dir.mkdir(parents=True)
        (capture_dir / 'events.jsonl').write_text('{"type":"session_started"}\n')
        (capture_dir / 'loopback.wav').write_bytes(b'RIFF-private-audio')
        self.log_dir.mkdir(parents=True)
        (self.log_dir / 'gui.log').write_text('gui log line\n')
        (self.log_dir / 'gui-fatal.log').write_text('fatal line\n')
        manager.stop()
        destination = Path(self.temp.name) / 'out' / 'diagnostics.zip'
        manager.export(destination)
        with zipfile.ZipFile(destination) as archive:
            names = set(archive.namelist())
            self.assertIn('manifest.json', names)
            self.assertIn('diagnostics/meta.json', names)
            self.assertIn('diagnostics/environment.json', names)
            self.assertIn('diagnostics/diagnostics.jsonl', names)
            self.assertIn('captures/s-1/events.jsonl', names)
            self.assertIn('logs/gui.log', names)
            self.assertIn('logs/gui-fatal.log', names)
            self.assertFalse(any(name.endswith('.wav') for name in names))
            manifest = json.loads(archive.read('manifest.json'))
            self.assertEqual(manifest['capture_sessions'], ['s-1'])
            self.assertEqual(manifest['excluded'],
                             ['wav audio', 'window screenshots', 'chat content'])

    def test_interrupted_session_is_recovered_and_exportable(self):
        first = self.manager()
        directory = first.start()
        recorder_diagnostics.emit('source', 'helper_spawn', pid=1)
        first._log.close()
        second = self.manager()
        second.recover_interrupted()
        self.assertTrue(second.has_exportable())
        meta = json.loads((directory / 'meta.json').read_text())
        self.assertEqual(meta['status'], 'interrupted')
        # Resuming after an abnormal exit appends to the same evidence folder.
        self.assertTrue(second.resume_if_enabled())
        resumed_meta = json.loads((directory / 'meta.json').read_text())
        self.assertEqual(resumed_meta['status'], 'active')
        self.assertEqual(resumed_meta['resume_count'], 1)
        destination = second.export(Path(self.temp.name) / 'recovered.zip')
        with zipfile.ZipFile(destination) as archive:
            events = archive.read('diagnostics/diagnostics.jsonl').decode()
            self.assertIn('helper_spawn', events)
            self.assertIn('resumed', events)

    def test_close_for_exit_finalizes_but_keeps_enabled_preference(self):
        manager = self.manager()
        directory = manager.start()
        manager.close_for_exit()
        self.assertFalse(manager.enabled)
        self.assertTrue(config_mod.diagnostics_enabled(self.store))
        self.assertEqual(json.loads((directory / 'meta.json').read_text())['status'],
                         'completed')

    def test_capped_log_rotates_and_keeps_bounded_segments(self):
        directory = Path(self.temp.name) / 'capped'
        directory.mkdir()
        log = _CappedJsonl(directory, max_bytes=1024, max_segments=MAX_LOG_SEGMENTS)
        for index in range(200):
            log.write(json.dumps({'index': index, 'padding': 'x' * 80}))
        log.close()
        files = sorted(directory.glob('diagnostics.jsonl*'))
        self.assertLessEqual(len(files), MAX_LOG_SEGMENTS)
        self.assertTrue(any(path.name.endswith('.1') for path in files))
        self.assertIn('199', (directory / 'diagnostics.jsonl').read_text())

    def test_env_override_and_export_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict('os.environ', {'GUI_DIAGNOSTICS_DIR': tmp}):
                self.assertEqual(default_root(), Path(tmp))
        manager = self.manager()
        path = manager.default_export_path(now=1_800_000_000.0)
        stamp = time.strftime('%Y%m%d-%H%M%S', time.localtime(1_800_000_000.0))
        self.assertEqual(path.name, f'MeetingAdvisor-diagnostics-{stamp}.zip')


if __name__ == '__main__':
    unittest.main()
