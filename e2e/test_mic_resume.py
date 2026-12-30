"""Real Recorder and Advisor WebSocket, with a one-shot mic STT failure."""
import asyncio
import struct
import tempfile
import time
import unittest
from pathlib import Path

from advisor.ingest import IngestServer, serve_async
from advisor.store import SessionStore
from advisor.stt_client import StopResult
from recorder.audio.frames import AudioFrame
from recorder.uplink import SourceUplink


class FaultingStt:
    def __init__(self):
        self.streams = {'mic': [], 'loopback': []}
        self.replaying = asyncio.Event()
        self.allow_replay = asyncio.Event()

    def open(self, session_id, source, on_final):
        streams = self.streams[source]
        sink = _Sink(self, source, len(streams))
        streams.append(sink)
        return sink


class _Sink:
    def __init__(self, factory, source, attempt):
        self.factory = factory
        self.source = source
        self.attempt = attempt
        self.received = []

    async def feed(self, pcm):
        if self.source == 'mic' and self.attempt == 0 and self.received:
            raise RuntimeError('simulated STT failure on second mic frame')
        if self.source == 'mic' and self.attempt == 1 and not self.received:
            self.factory.replaying.set()
            await self.factory.allow_replay.wait()
        self.received.append(struct.unpack_from('<h', pcm)[0])

    async def gap(self):
        pass

    async def close(self):
        return StopResult(True)


class MicResumeTests(unittest.IsolatedAsyncioTestCase):
    async def wait_for_ack(self, uplink, sequence):
        async with asyncio.timeout(5):
            while uplink.stats()['acked_sequence'] < sequence:
                await asyncio.sleep(0.01)

    def offer(self, uplink, sequence):
        # Distinct payloads let us check exactly what the replacement sink got.
        uplink.offer(AudioFrame(uplink.source_id, sequence, 0, 16000, 1,
                                struct.pack('<f', sequence / 8) * 1600,
                                time.monotonic()))

    async def test_server_disconnect_only_mic_then_replays_unacked_frame(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / 'advisor.sqlite3'
            SessionStore.initialize(db)
            store = SessionStore(db)
            self.addCleanup(store.close)
            store.register_device('dev-A', 'ou_A', now=time.time())
            store.update_presence('dev-A', 'joined', 'vc-1', now=time.time())
            session, *_ = store.create_session(
                owner_open_id='ou_A', meeting_no='123456789', title='Mic resume',
                event_calendar_id='cal_x', event_id='evt_y', description='',
                vc_meeting_id='vc-1', now=time.time())
            assert session is not None
            session_id = session['session_id']
            token_row = store.session_token(session_id)
            assert token_row is not None
            token = token_row['stream_token']
            stt = FaultingStt()
            ingest = IngestServer(store, stt, host='127.0.0.1', port=0, ack_every_frames=1)
            with self.assertLogs('advisor.ingest', level='INFO') as logs:
                async with serve_async(ingest) as server:
                    url = f'ws://127.0.0.1:{server.sockets[0].getsockname()[1]}/ingest'
                    mic, loopback = uplinks = tuple(
                        SourceUplink(source, session_id=session_id, event='cal_x/evt_y',
                                     url=url, token=token, handshake_timeout=3)
                        for source in ('mic', 'loopback'))
                    try:
                        for uplink in uplinks:
                            uplink.start()
                            self.offer(uplink, 1)
                        await asyncio.gather(self.wait_for_ack(mic, 1),
                                             self.wait_for_ack(loopback, 1))

                        # This send has no ACK until it is replayed after the reconnect.
                        self.offer(mic, 2)
                        await asyncio.wait_for(stt.replaying.wait(), timeout=5)
                        self.assertEqual(mic.stats()['acked_sequence'], 1)
                        self.offer(loopback, 2)
                        await self.wait_for_ack(loopback, 2)
                        self.assertEqual(loopback.stats()['reconnects'], 0)

                        self.offer(mic, 3)
                        stt.allow_replay.set()
                        await self.wait_for_ack(mic, 3)
                        self.assertEqual(mic.stats()['reconnects'], 1)
                        self.assertEqual([s.received for s in stt.streams['mic']],
                                         [[4095], [8191, 12287]])
                        self.assertEqual([s.received for s in stt.streams['loopback']],
                                         [[4095, 8191]])
                        await asyncio.gather(*(asyncio.to_thread(u.stop_clean) for u in uplinks))
                        for uplink in uplinks:
                            self.assertEqual(uplink.exit_code, 0)
                            row = store.source_row(session_id, uplink.source_id)
                            assert row is not None
                            self.assertEqual(row['state'], 'drained')
                    finally:
                        stt.allow_replay.set()
                        for uplink in uplinks:
                            uplink.stop_interrupt()
                        await asyncio.gather(*(asyncio.to_thread(u.join, 5) for u in uplinks))
            self.assertTrue(any('source=mic resume=True first_sequence=2 acked=1' in line
                                for line in logs.output), logs.output)
