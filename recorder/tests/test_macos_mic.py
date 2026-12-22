import struct
import subprocess
import sys
import unittest

from recorder import diagnostics
from recorder.audio.frames import AudioFrame, SourceEvent
from recorder.audio.macos_mic import MacFeishuMicSource
from recorder.audio.macos_mute import MacFeishuMuteDetector, ensure_helper_binary


class Detector:
    def __init__(self):
        self.state = {'known': False, 'muted': None, 'detail': ''}

    def get_state(self):
        return dict(self.state)

    def start(self):
        pass

    def stop(self):
        pass


class Stream:
    def __init__(self):
        self.started = False
        self.closed = False

    def start(self):
        self.started = True

    def stop(self):
        self.started = False

    def close(self):
        self.closed = True


class Backend:
    def __init__(self):
        self.streams = []

    def open(self, callback):
        stream = Stream()
        self.streams.append(stream)
        return stream


class MacMicTests(unittest.TestCase):
    def setUp(self):
        self.detector = Detector()
        self.backend = Backend()
        self.now = [10.0]
        self.source = MacFeishuMicSource(detector=self.detector, backend=self.backend,
                                         clock=lambda: self.now[0])
        self.items = []
        self.source._sink = self.items.append

    def set_state(self, known, muted):
        self.detector.state = {'known': known, 'muted': muted, 'detail': ''}
        self.source._tick()

    def test_only_confirmed_unmute_opens_and_muting_closes(self):
        self.set_state(False, None)
        self.set_state(True, True)
        self.assertEqual(self.backend.streams, [])
        self.set_state(True, False)
        self.assertTrue(self.backend.streams[0].started)
        self.set_state(True, True)
        self.assertTrue(self.backend.streams[0].closed)
        self.set_state(True, False)
        self.assertEqual(len(self.backend.streams), 2)
        events = [item.type for item in self.items if isinstance(item, SourceEvent)]
        self.assertIn('gap_begin', events)
        self.assertIn('gap_end', events)

    def test_callback_rechecks_gate_before_retaining_audio(self):
        self.set_state(True, False)
        data = struct.pack('<160f', *([0.5] * 160))
        self.source._callback(data, 160, None, None)
        self.detector.state = {'known': False, 'muted': None}
        self.source._callback(data, 160, None, None)
        frames = [item for item in self.items if isinstance(item, AudioFrame)]
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0].sample_offset, 0)
        self.assertEqual(struct.unpack('<f', frames[0].data[:4])[0], 0.5)

    def test_manual_pause_and_silence_never_read_microphone(self):
        self.set_state(True, False)
        self.source.pause()
        self.assertTrue(self.backend.streams[0].closed)
        self.now[0] += 0.2
        self.source._tick()
        self.assertEqual(len(self.backend.streams), 1)
        self.now[0] += 0.2
        self.source._tick()
        frames = [item for item in self.items if isinstance(item, AudioFrame)]
        self.assertEqual(len(frames), 1)
        self.assertEqual(set(frames[0].data), {0})
        self.source.resume()
        self.source._tick()
        self.assertEqual(len(self.backend.streams), 2)

    def test_stats_exposes_meeting_presence_independent_of_mute(self):
        self.detector.state = {'known': False, 'muted': None, 'detail': '',
                               'in_meeting': False, 'source': 'error'}
        self.source._tick()
        self.assertFalse(self.source.stats()['in_meeting'])
        self.assertEqual(self.source.stats()['source'], 'error')
        self.detector.state = {'known': True, 'muted': True, 'detail': '',
                               'in_meeting': True, 'source': 'meeting_state'}
        self.source._tick()
        self.assertTrue(self.source.stats()['in_meeting'])
        self.assertEqual(self.source.stats()['source'], 'meeting_state')


    def test_detector_and_gate_emit_diagnostic_transitions(self):
        rows = []
        diagnostics.set_sink(rows.append)
        self.addCleanup(diagnostics.set_sink, None)
        detector = MacFeishuMuteDetector(clock=lambda: self.now[0])
        detector.apply(False, 'meeting_state', 'open', True)
        detector.apply(False, 'meeting_state', 'open', True)
        detector.apply(True, 'meeting_state', 'muted', True)
        detector.apply(True, 'meeting_state', 'muted', True)
        detector_events = [row for row in rows if row['category'] == 'mic'
                           and row['event'] == 'detector']
        muted_values = [row['muted'] for row in detector_events]
        self.assertIn(False, muted_values)
        self.assertIn(None, muted_values)
        self.assertEqual(muted_values[-1], True)

        self.set_state(True, False)
        self.now[0] += 1.0
        self.source.pause()
        self.assertTrue(self.source.stats()['manual_pause'])
        self.source._tick()
        self.now[0] += 6.0
        self.source.resume()
        self.source._tick()
        self.now[0] += 6.0
        self.set_state(True, True)
        names = [(row['event'], row.get('reason')) for row in rows
                 if row['category'] == 'mic']
        self.assertIn(('stream_open', None), names)
        self.assertIn(('stream_close', 'manual_pause'), names)
        self.assertIn(('stream_close', 'muted'), names)
        gates = [row for row in rows if row['event'] == 'gate']
        self.assertTrue(any(row['reason'] == 'manual_pause' for row in gates))
        self.assertTrue(any(row['reason'] == 'muted' for row in gates))
        self.assertFalse(self.source.stats()['stream_open'])

    @unittest.skipUnless(sys.platform == 'darwin', 'Swift helper requires macOS')
    def test_speaking_levels_keep_stream_open_and_mute_or_unknown_close_it(self):
        binary = ensure_helper_binary()
        detector = MacFeishuMuteDetector(clock=lambda: self.now[0])
        self.source.detector = detector
        data = struct.pack('<160f', *([0.5] * 160))

        def observe(kind):
            output = subprocess.check_output([str(binary), '--check-toolbar', kind], text=True).strip()
            muted = {'false': False, 'true': True, 'unknown': None}[output]
            detector.apply(muted, 'toolbar', kind, True)
            self.source._tick()

        for kind in ('open', 'open', 'green-25', 'green-75', 'green-100',
                     'compact-green-100', 'green-50', 'open'):
            observe(kind)
        self.assertEqual(len(self.backend.streams), 1)
        self.assertTrue(self.backend.streams[0].started)
        self.assertFalse(self.backend.streams[0].closed)
        self.source._callback(data, 160, None, None)
        self.assertEqual(sum(isinstance(item, AudioFrame) for item in self.items), 1)
        observe('muted-green')
        self.assertTrue(self.backend.streams[0].closed)
        self.source._callback(data, 160, None, None)
        self.assertEqual(sum(isinstance(item, AudioFrame) for item in self.items), 1)
        observe('green-100')
        self.assertEqual(len(self.backend.streams), 1)
        observe('green-100')
        self.assertEqual(len(self.backend.streams), 2)
        observe('no-camera-green')
        self.assertTrue(self.backend.streams[1].closed)
        self.source._callback(data, 160, None, None)
        self.assertEqual(sum(isinstance(item, AudioFrame) for item in self.items), 1)


if __name__ == '__main__':
    unittest.main()
