"""Send real converted virtual audio and gated mic through shared CaptureJob."""
import importlib.util
import asyncio
from pathlib import Path
import tempfile
import threading
import unittest

import numpy as np

from fixtures import inventory, settings
from test_loopback import FakeBackend, wait_for
from monterey_client.devices import validate_route
from monterey_client.loopback import VirtualLoopbackSource
from gui.capture import CaptureJob
from recorder.audio.macos_mic import MacFeishuMicSource

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('shared_capture_tests', ROOT / 'gui/tests/test_capture.py')
shared = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shared)


class CleanIngest(shared.FakeIngest):
    def start(self):
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()
        self.started.wait(5)
        return self

    def _serve(self):
        try:
            super()._serve()
        except asyncio.CancelledError:
            pass
        finally:
            pending = asyncio.all_tasks(self.loop)
            for task in pending:
                task.cancel()
            self.loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            self.loop.close()

    def stop(self):
        def cancel():
            for task in asyncio.all_tasks(self.loop):
                task.cancel()
        self.loop.call_soon_threadsafe(cancel)
        self.thread.join(5)


class FakeDetector:
    muted = False

    def start(self):
        pass

    def stop(self):
        pass

    def get_state(self):
        return {'known': True, 'muted': self.muted, 'in_meeting': True,
                'detail': 'fixture'}


class MicBackend(FakeBackend):
    def open(self, callback):
        # MacFeishuMicSource and the virtual source use different backend signatures.
        stream, _rate, _channels = super().open(None, callback)
        return stream


class UplinkIntegrationTests(unittest.TestCase):
    def test_dual_source_upload_mute_gating_and_clean_end(self):
        server = CleanIngest().start()
        self.addCleanup(server.stop)
        backend = FakeBackend()
        loopback = VirtualLoopbackSource(lambda: validate_route(inventory(), settings()), backend=backend)
        detector, microphone = FakeDetector(), MicBackend()
        mic = MacFeishuMicSource(detector=detector, backend=microphone, interval=0.01)
        with tempfile.TemporaryDirectory() as directory:
            args = {'session': 'monterey-test', 'event': 'cal/event',
                    'url': f'ws://127.0.0.1:{server.port}/ingest', 'token': 'fixture', 'mic': True}
            job = CaptureJob(args, out_root=directory, sources=[loopback, mic])
            job.start()
            try:
                wait_for(lambda: len(backend.streams) == 1 and len(microphone.streams) == 1)
                backend.streams[0].push(4800)
                data = (np.ones(1600, dtype='<f4') * 0.2).tobytes()
                microphone.streams[0].callback(data, 1600, None, False)
                wait_for(lambda: bool(server.frames.get('loopback')) and bool(server.frames.get('mic')))
                detector.muted = True
                wait_for(lambda: microphone.streams[0].closed)
                offset = mic._offset
                microphone.streams[0].callback(data, 1600, None, False)
                self.assertEqual(mic._offset, offset)
                detector.muted = False
                wait_for(lambda: len(microphone.streams) == 2)
            finally:
                job.request_stop()
                self.assertTrue(job.wait(timeout=10))
            self.assertEqual(job.result['exit_code'], 0, job.result)
            self.assertEqual(set(server.stream_ends), {'loopback', 'mic'})
            self.assertTrue(all(sequence > 0 for sequence in server.stream_ends.values()))
            self.assertTrue((Path(directory) / 'monterey-test/loopback.wav').exists())
            self.assertTrue((Path(directory) / 'monterey-test/mic.wav').exists())
