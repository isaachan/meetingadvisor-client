"""WS uplink client per CONTRACT_RECORDER_STREAM v1 (one connection per source).

Wire sequence numbers follow the capture sequence within each epoch and are
stable across reconnects (required for idempotent deduplication). Unacked
frames are buffered in a bounded deque (retransmission window); overflow is
counted explicitly, never silently stretched. Ctrl-C never fabricates
stream_end; clean stops (--duration, orderly shutdown) do.
"""
import json
import logging
import struct
import threading
import time
from collections import deque

from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

from . import diagnostics as diag
from .audio.frames import AudioFrame, SourceEvent

MAX_FRAME_BYTES = 1_048_576
FATAL_AUTH_CODES = ('bad_token', 'bad_binding', 'bad_protocol', 'bad_message')
BACKOFF_S = (0.5, 1, 2, 5, 10)
_SEND_BATCH = 32   # frames per loop cycle: ≥10x realtime for ~30ms frames
_MAX_INFLIGHT = 2048  # send-ahead bound (frames beyond the acked cursor)


LOG = logging.getLogger(__name__)


class UplinkExit(Exception):
    def __init__(self, code, reason):
        self.code, self.reason = code, reason
        super().__init__(reason)


def float32_to_int16(data: bytes) -> bytes:
    import array
    floats = array.array('f')
    floats.frombytes(data)
    out = array.array('h', (int(max(-1.0, min(1.0, v)) * 32766) for v in floats))
    return out.tobytes()


class SourceUplink:
    """Streams one audio source to the advisor ingest endpoint."""

    def __init__(self, source_id, *, session_id, event, url,
                 token, speaker=None, window=4096, clock=time.time,
                 reconnect_limit=8, handshake_timeout=10):
        self.source_id = source_id
        self.session_id = session_id
        self.event = event
        self.url = url
        self.token = token
        self.speaker = speaker
        self.window = window
        self.clock = clock
        self.reconnect_limit = reconnect_limit
        self.handshake_timeout = handshake_timeout
        self.buffer: deque[tuple[int, bytes, float]] = deque(maxlen=window)
        # Each boundary follows the last PCM frame offered before gap_begin.
        self._gaps: deque[int] = deque()
        self._gap_sent_through = -1  # capture sequence, on this connection only
        self._buffer_ready = threading.Condition()
        self._sequence_base = 0
        self._resume = False
        self._finish_requested = False
        self.acked = 0
        self._sent_upto = 0  # highest sequence sent on the CURRENT connection
        self.last_seq = 0
        self.reconnects = 0
        self.dropped_frames = 0
        self.sent_frames = 0
        self.exit_code = 0
        self.exit_reason = ''
        self.stopped = threading.Event()
        self.connected = threading.Event()
        self._thread = None

    def _log(self, event, **fields):
        LOG.info('uplink session=%s source=%s %s %s', self.session_id,
                 self.source_id, event, json.dumps(fields, ensure_ascii=False))
        diag.emit('uplink', event, session=self.session_id,
                  source=self.source_id, **fields)

    # -- capture side ----------------------------------------------------------

    def offer(self, item) -> None:
        """CaptureSession subscriber callback; never blocks the producer."""
        if self.stopped.is_set():
            return
        if isinstance(item, AudioFrame):
            if item.frames == 0:
                return
            pcm = float32_to_int16(item.data)
            if len(pcm) + 4 > MAX_FRAME_BYTES:
                with self._buffer_ready:
                    self.dropped_frames += 1
                return
            wall = self.clock() + (item.captured_monotonic - time.monotonic())
            with self._buffer_ready:
                if self._finish_requested:
                    return
                if len(self.buffer) == self.window:
                    self.dropped_frames += 1
                self.last_seq = item.seq
                self.buffer.append((item.seq, pcm, wall))
                if self.buffer:
                    # No retained PCM separates gaps older than the window.
                    while len(self._gaps) > 1 and self._gaps[1] < self.buffer[0][0]:
                        self._gaps.popleft()
                self._buffer_ready.notify()
        elif isinstance(item, SourceEvent) and item.type == 'gap_begin':
            with self._buffer_ready:
                if not self._finish_requested and (not self._gaps or self._gaps[-1] != self.last_seq):
                    self._gaps.append(self.last_seq)
                    self._buffer_ready.notify()

    # -- streaming ---------------------------------------------------------------

    def start(self):
        self._thread = threading.Thread(target=self._run, name=f'uplink-{self.source_id}',
                                        daemon=True)
        self._thread.start()

    def join(self, timeout=10):
        if self._thread is not None:
            self._thread.join(timeout=timeout)

    def stop_clean(self):
        """Clean stop: request stream_end (used for --duration / orderly exit)."""
        with self._buffer_ready:
            self._finish_requested = True
            self._buffer_ready.notify()
        self.stopped.wait(timeout=15)

    def stop_interrupt(self):
        """Ctrl-C: no stream_end, buffer preserved for a later resume."""
        self.stopped.set()
        with self._buffer_ready:
            self._buffer_ready.notify()

    def _run(self):
        attempts = 0
        while not self.stopped.is_set():
            try:
                self._one_connection()
                return
            except _StaleSequence:
                if self._resume:
                    self._reset_epoch()
                self._log('retry', code='stale_sequence')
            except UplinkExit as exc:
                self.exit_code, self.exit_reason = exc.code, exc.reason
                self._log('exit', code=exc.code, reason=exc.reason)
                self.stopped.set()
                return
            except (OSError, WebSocketException) as exc:
                self._log('connection_lost', error=exc.__class__.__name__, attempt=attempts + 1)
            finally:
                self.connected.clear()
            attempts += 1
            self.reconnects += 1
            if attempts > self.reconnect_limit:
                self.exit_code, self.exit_reason = 3, 'retries exhausted'
                self._log('exit', code=3, reason='retries exhausted')
                self.stopped.set()
                return
            backoff = BACKOFF_S[min(attempts - 1, len(BACKOFF_S) - 1)]
            self._log('backoff', seconds=backoff, buffered=len(self.buffer))
            self.stopped.wait(backoff)

    def _reset_epoch(self):
        with self._buffer_ready:
            self.dropped_frames += len(self.buffer)
            self.buffer.clear()
            self._gaps.clear()
            self.last_seq = 0
            self.acked = self._sent_upto = self._sequence_base = 0
            self._resume = False

    def _one_connection(self):
        with self._buffer_ready:
            self._buffer_ready.wait_for(lambda: bool(self.buffer) or self._finish_requested
                                        or self.stopped.is_set())
            if self.stopped.is_set():
                return
            resume = self._resume
            if self.buffer:
                capture_seq, _, wall = self.buffer[0]
                if not resume:
                    self._sequence_base = capture_seq - 1
                first_sequence = capture_seq - self._sequence_base
            else:  # Clean stop with no pending audio.
                first_sequence, wall = self.acked + 1, self.clock()
        self._log('connecting', resume=resume, first_sequence=first_sequence,
                  acked=self.acked, buffered=len(self.buffer))
        with connect(self.url, open_timeout=self.handshake_timeout,
                     close_timeout=5, max_size=MAX_FRAME_BYTES, proxy=None) as ws:
            start = {'type': 'start', 'protocol': 1, 'session_id': self.session_id,
                     'stream_token': self.token, 'source': self.source_id,
                     'event': self.event, 'resume': resume,
                     'first_sequence': first_sequence,
                     'wall_clock_at': _iso(wall)}
            if self.source_id == 'mic':
                start['speaker'] = self.speaker or '本机'
            ws.send(json.dumps(start))
            message = _recv_json(ws, timeout=self.handshake_timeout)
            if message is None:
                raise ConnectionLost('no greeting')
            if message.get('type') == 'error':
                self._raise_for_code(message.get('code'), message.get('message'))
            if message.get('type') != 'started':
                raise UplinkExit(3, f'unexpected greeting: {message.get("type")}')
            server_acked = int(message.get('acked_sequence') or 0)
            # A new connection has a fresh recognizer. Gaps preceding PCM
            # that won't be replayed can be forgotten; the others must travel
            # with the same before/after ordering as on the first connection.
            self._gap_sent_through = self._sequence_base + server_acked if resume else -1
            self._trim(server_acked)
            self._sent_upto = self.acked
            self._resume = True
            self._log('started', stream_id=message.get('stream_id'), server_acked=server_acked)
            self.connected.set()
            while not self.stopped.is_set():
                with self._buffer_ready:
                    if (not self._finish_requested and
                            self.last_seq - self._sequence_base <= self._sent_upto and
                            (not self._gaps or self._gaps[-1] <= self._gap_sent_through)):
                        self._buffer_ready.wait(timeout=0.02)
                    pending = list(self.buffer)
                    gaps = [g for g in self._gaps if g > self._gap_sent_through]
                    finishing = self._finish_requested
                if self.stopped.is_set():
                    return
                if self._send_pending(ws, pending, gaps, first_sequence) and finishing:
                    self._stream_end(ws)
                    return
                for _ in range(4):
                    message = _recv_json(ws, timeout=0.005)
                    if message is None:
                        break
                    kind = message.get('type')
                    if kind == 'ack':
                        self._trim(int(message.get('sequence') or 0))
                    elif kind == 'error':
                        self._raise_for_code(message.get('code'), message.get('message'))
                    elif kind == 'stopped':
                        self._log('stopped_by_server', acked=message.get('acked_sequence'),
                                  stats=self.stats())
                        self.stopped.set()
                        return

    def _send_pending(self, ws, pending, gaps, first_sequence):
        """Merge PCM and boundaries from one snapshot; False if batch/ACK limited."""
        boundaries = iter(gaps)
        gap = next(boundaries, None)
        sent = 0
        for capture_seq, pcm, _ in pending:
            seq = capture_seq - self._sequence_base
            if seq <= self._sent_upto:
                continue
            while gap is not None and gap < capture_seq:
                self._send_gap(ws, gap)
                gap = next(boundaries, None)
            if (sent >= _SEND_BATCH or
                    seq - max(self.acked, first_sequence - 1) > _MAX_INFLIGHT):
                return False
            ws.send(struct.pack('<I', seq) + pcm)
            self.sent_frames += 1
            self._sent_upto = seq
            sent += 1
        while gap is not None:
            self._send_gap(ws, gap)
            gap = next(boundaries, None)
        return True

    def _send_gap(self, ws, boundary):
        ws.send(json.dumps({'type': 'gap'}))
        self._gap_sent_through = boundary
        with self._buffer_ready:
            self._prune_gaps()

    def _stream_end(self, ws):
        last = self._sent_upto
        self._log('stream_end', last_sequence=last)
        ws.send(json.dumps({'type': 'stream_end', 'last_sequence': last}))
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            message = _recv_json(ws, timeout=1.0)
            if message is None:
                continue
            if message.get('type') == 'stopped':
                self._trim(int(message.get('acked_sequence') or 0))
                self._log('stopped_by_server', acked=self.acked, stats=self.stats())
                break
            if message.get('type') == 'ack':
                self._trim(int(message.get('sequence') or 0))
            if message.get('type') == 'error':
                self._raise_for_code(message.get('code'), message.get('message'))
        self.stopped.set()

    def _trim(self, acked):
        with self._buffer_ready:
            self.acked = max(self.acked, acked)
            while self.buffer and self.buffer[0][0] - self._sequence_base <= self.acked:
                self.buffer.popleft()
            self._prune_gaps()

    def _prune_gaps(self):
        cutoff = min(self._gap_sent_through, self.acked + self._sequence_base)
        while self._gaps and self._gaps[0] <= cutoff:
            self._gaps.popleft()

    def _raise_for_code(self, code, detail):
        if code == 'stale_sequence':
            raise _StaleSequence
        if code in FATAL_AUTH_CODES:
            raise UplinkExit(2, f'{code}: {detail}')
        if code == 'session_ended':
            raise UplinkExit(3, 'session ended on server')
        if code == 'session_paused':
            # CONTRACT_RECORDER_STREAM v1.1: non-transient — reconnecting
            # would be rejected again; the user restarts capture manually
            # after the owner returns (GUI keeps the session visible).
            raise UplinkExit(3, 'session paused (owner left); restart capture later')
        raise OSError(f'{code}: {detail}')  # transient: reconnect with backoff

    def stats(self):
        return {'source': self.source_id, 'sent_frames': self.sent_frames,
                'acked_sequence': self.acked, 'buffered': len(self.buffer),
                'reconnects': self.reconnects, 'dropped_frames': self.dropped_frames}


class _StaleSequence(Exception):
    pass


def _recv_json(ws, timeout):
    try:
        raw = ws.recv(timeout=timeout)
    except TimeoutError:
        return None
    except WebSocketException as exc:
        raise ConnectionLost(str(exc)) from exc
    if isinstance(raw, bytes):
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


class ConnectionLost(OSError):
    """Peer closed the connection; the uplink reconnects with backoff."""


def _iso(now: float) -> str:
    from datetime import datetime, timezone
    return datetime.fromtimestamp(now, timezone.utc).isoformat()
