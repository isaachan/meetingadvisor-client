"""Exercise real subprocess pipes for loader failures and startup/restart events."""
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from recorder.audio.frames import SourceEvent
from recorder.audio.sck_capture import SourceStartError, SwiftLoopbackSource, _STDERR_LIMIT

LIVE = '''
import json, sys
print(json.dumps({'event': 'format', 'rate': 16000, 'channels': 1}), file=sys.stderr, flush=True)
print(json.dumps({'event': 'started', 'mode': 'audio-only'}), file=sys.stderr, flush=True)
sys.stdin.readline()
'''


class SCKStartupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.helper = Path(self.temp.name) / 'helper'
        self.events = []
        self.source = SwiftLoopbackSource(binary=self.helper, silent_restart_s=60)
        self.addCleanup(self.source.stop)

    def helper_code(self, code):
        self.helper.write_text(f'#!{sys.executable}\n' + code)
        self.helper.chmod(0o755)

    def test_dyld_exit_fails_promptly_and_logs_original_stderr(self):
        message = 'dyld: Library not loaded: /usr/lib/swift/libswift_DarwinFoundation3.dylib'
        self.helper_code(f'import sys\nprint({message!r}, file=sys.stderr)\nsys.exit(6)\n')
        started = time.monotonic()
        with self.assertLogs('recorder.audio.sck_capture', level='ERROR') as logs:
            with self.assertRaisesRegex(SourceStartError, 'exit_code=6'):
                self.source.start(self.events.append)
        self.assertLess(time.monotonic() - started, 3)
        self.assertIn(message, '\n'.join(logs.output))
        self.assertIsNone(self.source._proc)

    def test_silent_exit_is_failure_even_with_exit_code_zero(self):
        self.helper_code('pass\n')
        with self.assertRaisesRegex(SourceStartError, 'exit_code=0'):
            self.source.start(self.events.append)

    def test_error_event_wakes_startup_without_waiting_for_process_exit(self):
        self.helper_code("import sys\nprint('{\"event\":\"error\",\"message\":\"capture denied\"}', "
                         "file=sys.stderr, flush=True)\nsys.stdin.readline()\n")
        started = time.monotonic()
        with self.assertRaisesRegex(SourceStartError, 'capture denied'):
            self.source.start(self.events.append)
        self.assertLess(time.monotonic() - started, 3)

    def test_stopped_event_wakes_startup(self):
        self.helper_code("import sys\nprint('{\"event\":\"stopped\",\"reason\":\"no-target\"}', "
                         "file=sys.stderr, flush=True)\nsys.stdin.readline()\n")
        started = time.monotonic()
        with self.assertRaisesRegex(SourceStartError, 'no-target'):
            self.source.start(self.events.append)
        self.assertLess(time.monotonic() - started, 3)

    def test_alive_but_unresponsive_helper_still_times_out(self):
        self.helper_code('import sys\nsys.stdin.readline()\n')
        with patch('recorder.audio.sck_capture._START_TIMEOUT_S', 0.2):
            with self.assertRaisesRegex(SourceStartError, 'timeout') as caught:
                self.source.start(self.events.append)
        self.assertNotIn('exit_code=-9', str(caught.exception))
        self.assertIsNone(self.source._proc)

    def test_stderr_tail_is_bounded_and_tolerates_invalid_utf8(self):
        self.helper_code('import sys\nsys.stderr.buffer.write(b"x" * 50000 + b"\\xffFINAL")\n'
                         'sys.stderr.buffer.flush()\nsys.exit(7)\n')
        with self.assertLogs('recorder.audio.sck_capture', level='ERROR') as logs:
            with self.assertRaises(SourceStartError):
                self.source.start(self.events.append)
        self.assertEqual(len(self.source._stderr_tail), _STDERR_LIMIT)
        self.assertIn('FINAL', '\n'.join(logs.output))

    def test_invalid_status_rows_do_not_prevent_live_capture_and_resume(self):
        self.helper_code('import sys\nprint("null\\n[]\\nnot-json", file=sys.stderr, flush=True)\n' + LIVE)
        resumed = threading.Event()

        def sink(event):
            self.events.append(event)
            if sum(isinstance(item, SourceEvent) and item.type == 'helper_started'
                   for item in self.events) == 2:
                resumed.set()

        self.source.start(sink)
        self.assertTrue(self.source._live.is_set())
        self.source.pause()
        self.source.resume()
        self.assertTrue(self.source._live.is_set())
        self.assertTrue(resumed.wait(2))
        self.assertEqual(sum(isinstance(event, SourceEvent) and event.type == 'helper_started'
                             for event in self.events), 2)

    def test_resume_failure_has_real_reason_without_successful_gap_end(self):
        self.helper_code(LIVE)
        self.source.start(self.events.append)
        self.source.pause()
        self.helper_code('import sys\nprint("dyld: missing library", file=sys.stderr)\nsys.exit(6)\n')
        self.events.clear()
        self.source.resume()
        errors = [event for event in self.events
                  if isinstance(event, SourceEvent) and event.type == 'device_error']
        self.assertEqual(len(errors), 1)
        self.assertIn('exit_code=6', json.dumps(errors[0].detail))
        self.assertNotIn('gap_end', [event.type for event in self.events])

    def test_format_mismatch_is_rejected_on_start(self):
        self.helper_code(LIVE.replace('16000', '48000'))
        with self.assertRaisesRegex(SourceStartError, 'format mismatch'):
            self.source.start(self.events.append)
