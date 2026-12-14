import threading
import time
import unittest

import numpy as np

from fixtures import inventory, settings
from monterey_client.devices import validate_route
from monterey_client.loopback import Converter, VirtualLoopbackSource
from recorder.audio.frames import AudioFrame, SourceEvent


def wait_for(predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() >= deadline:
            raise AssertionError('timed out waiting for audio state')
        time.sleep(0.005)


class FakeStream:
    def __init__(self, callback):
        self.callback = callback
        self.active = False
        self.closed = False

    def start(self):
        self.active = True

    def stop(self):
        self.active = False

    def close(self):
        self.closed = True

    def push(self, count=4800, status=False):
        samples = np.ones((count, 2), dtype=np.float32) * 0.2
        self.callback(samples.tobytes(), count, None, status)


class FakeBackend:
    def __init__(self):
        self.streams = []

    def open(self, _route, callback):
        stream = FakeStream(callback)
        self.streams.append(stream)
        return stream, 48000, 2


class ConverterTests(unittest.TestCase):
    def test_chunk_boundaries_do_not_change_sample_count_or_signal(self):
        samples = np.sin(2 * np.pi * 1000 * np.arange(48000) / 48000).astype(np.float32)
        stereo = np.column_stack([samples, samples])
        converter = Converter(48000, 2)
        chunks = [converter.convert(chunk.tobytes()) for chunk in np.array_split(stereo, 73)]
        result = np.frombuffer(b''.join(chunks) + converter.finish(), dtype='<f4')
        self.assertEqual(len(result), 16000)
        self.assertGreater(np.sqrt(np.mean(result[500:-500] ** 2)), 0.70)

    def test_downsampling_suppresses_out_of_band_aliasing(self):
        samples = np.sin(2 * np.pi * 12000 * np.arange(48000) / 48000).astype(np.float32)
        converter = Converter(48000, 1)
        result = np.frombuffer(converter.convert(samples.tobytes()) + converter.finish(), dtype='<f4')
        self.assertLess(np.sqrt(np.mean(result[500:-500] ** 2)), 0.001)

    def test_non_finite_input_is_sanitized(self):
        converter = Converter(16000, 1)
        data = np.array([float('nan'), float('inf'), float('-inf')] * 2000, dtype='<f4')
        result = np.frombuffer(converter.convert(data.tobytes()) + converter.finish(), dtype='<f4')
        self.assertTrue(np.isfinite(result).all())


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.available = True
        self.backend = FakeBackend()
        self.events = []
        self.route = validate_route(inventory(), settings())

        def readiness():
            if not self.available:
                raise RuntimeError('device unplugged')
            return self.route
        self.source = VirtualLoopbackSource(readiness, backend=self.backend, check_interval=0.03)
        self.source.start(self.events.append)
        self.addCleanup(self.source.stop)

    def kinds(self):
        return [x.type for x in self.events if isinstance(x, SourceEvent)]

    def frames(self):
        return [x for x in self.events if isinstance(x, AudioFrame)]

    def test_pause_resume_preserves_sequence_and_explicit_gap(self):
        self.backend.streams[0].push()
        wait_for(lambda: len(self.frames()) > 0)
        self.source.pause()
        wait_for(lambda: 'gap_begin' in self.kinds())
        before = len(self.frames())
        self.backend.streams[0].push()
        time.sleep(0.06)
        self.assertEqual(len(self.frames()), before)
        self.source.resume()
        wait_for(lambda: 'gap_end' in self.kinds())
        self.backend.streams[-1].push()
        wait_for(lambda: len(self.frames()) > before)
        self.source.stop()
        frames = self.frames()
        self.assertEqual([f.seq for f in frames], list(range(1, len(frames) + 1)))
        for left, right in zip(frames, frames[1:]):
            self.assertEqual(left.end_offset, right.sample_offset)
        self.assertEqual(self.kinds().count('source_stopped'), 1)

    def test_disconnect_reconnect_emits_one_gap_and_closes_device(self):
        self.backend.streams[0].push()
        self.available = False
        wait_for(lambda: 'gap_begin' in self.kinds())
        self.assertTrue(self.backend.streams[0].closed)
        self.assertEqual(self.source.stats()['state'], 'error')
        self.available = True
        wait_for(lambda: 'gap_end' in self.kinds())
        self.backend.streams[-1].push()
        wait_for(lambda: len(self.frames()) > 0)
        self.source.stop()
        self.assertTrue(all(s.closed for s in self.backend.streams))
        self.assertEqual(self.kinds().count('gap_begin'), 1)

    def test_callback_overflow_is_a_gap_and_not_silent_loss(self):
        self.backend.streams[0].push(status=True)
        wait_for(lambda: 'gap_begin' in self.kinds())
        wait_for(lambda: 'gap_end' in self.kinds())
        self.assertTrue(self.backend.streams[0].closed)

    def test_stop_flushes_queued_samples_exactly_once(self):
        self.backend.streams[0].push(48000)
        self.source.stop()
        self.source.stop()
        self.assertEqual(sum(f.frames for f in self.frames()), 16000)
        self.assertEqual(self.kinds().count('source_stopped'), 1)

    def test_initial_preparation_error_does_not_start_a_worker(self):
        def unavailable():
            raise RuntimeError('not ready')
        source = VirtualLoopbackSource(unavailable, backend=FakeBackend())
        with self.assertRaisesRegex(RuntimeError, 'not ready'):
            source.start(self.events.append)
        self.assertIsNone(source._thread)
