"""Virtual-device capture with streaming resampling and explicit recovery gaps."""
import logging
import queue
import threading
import time
from typing import cast

import numpy as np
import soxr

from recorder.audio.frames import AudioFrame, SourceEvent
from recorder.audio.sources import AudioSource

LOG = logging.getLogger(__name__)


class SoundDeviceBackend:
    def open(self, route, callback):
        import sounddevice as sd
        devices = cast(list[dict], sd.query_devices())
        matches = [(i, d) for i, d in enumerate(devices)
                   if d['name'] == route.virtual['name'] and d['max_input_channels'] > 0]
        if len(matches) != 1:
            raise RuntimeError('虚拟音频设备不可用或名称重复，请重新打开兼容版后检测')
        index, info = matches[0]
        rate, channels = int(info['default_samplerate']), min(2, int(info['max_input_channels']))
        stream = sd.RawInputStream(device=index, samplerate=rate, channels=channels,
                                   dtype='float32', blocksize=max(1, rate // 50),
                                   callback=callback)
        return stream, rate, channels


class Converter:
    def __init__(self, rate, channels):
        self.channels = channels
        self.resampler = soxr.ResampleStream(rate, 16000, 1, dtype='float32', quality='HQ')

    def convert(self, data):
        samples = np.frombuffer(data, dtype='<f4').reshape(-1, self.channels)
        mono = np.ascontiguousarray(samples.mean(axis=1), dtype=np.float32)
        # Device glitches must not feed NaN/Inf into retention or the STT protocol.
        mono = np.nan_to_num(mono, nan=0.0, posinf=1.0, neginf=-1.0)
        return self.resampler.resample_chunk(mono).astype('<f4', copy=False).tobytes()

    def finish(self):
        return self.resampler.resample_chunk(np.empty(0, dtype=np.float32), last=True).astype('<f4', copy=False).tobytes()


class VirtualLoopbackSource(AudioSource):
    rate, channels, source_id = 16000, 1, 'loopback'

    def __init__(self, readiness, *, backend=None, clock=time.monotonic, check_interval=1.0):
        self.readiness = readiness
        self.backend = backend or SoundDeviceBackend()
        self.clock = clock
        self.check_interval = check_interval
        self._stop = threading.Event()
        self._paused = threading.Event()
        self._overflow = threading.Event()
        self._packets = queue.Queue(maxsize=100)
        self._thread = None
        self._stream = None
        self._converter = None
        self._sink = None
        self._seq = self._offset = self._reconnects = 0
        self._gap = False
        self._last_audio = 0.0
        self._next_check = 0.0
        self._route_key = None
        self._status_lock = threading.Lock()
        self._status = {'state': 'idle', 'detail': '等待虚拟设备'}

    def _event(self, kind, **detail):
        if self._sink is not None:
            self._sink(SourceEvent(self.source_id, kind, self.clock(), detail))

    def _state(self, state, detail):
        with self._status_lock:
            self._status = {'state': state, 'detail': detail, 'reconnects': self._reconnects}

    def _callback(self, data, _frames, _time, status):
        if self._stop.is_set() or self._paused.is_set():
            return
        self._last_audio = self.clock()
        if status:
            self._overflow.set()
            return
        try:
            self._packets.put_nowait(bytes(data))
        except queue.Full:
            self._overflow.set()

    def _open(self):
        route = self.readiness()
        stream, rate, channels = self.backend.open(route, self._callback)
        try:
            self._converter = Converter(rate, channels)
            stream.start()
        except Exception:
            stream.close()
            self._converter = None
            raise
        self._stream = stream
        self._route_key = self._key(route)
        self._last_audio = self.clock()
        self._next_check = self.clock() + self.check_interval
        self._state('open', '虚拟音频设备已连接')
        if self._gap:
            self._event('gap_end')
            self._gap = False

    @staticmethod
    def _key(route):
        return (route.virtual['id'], route.output['id'], tuple(route.output['subdevices']),
                route.microphone['uid'])

    def _frame(self, data):
        if data and self._sink is not None:
            self._seq += 1
            self._sink(AudioFrame(self.source_id, self._seq, self._offset,
                                  self.rate, self.channels, data, self.clock()))
            self._offset += len(data) // 4

    def _close(self, *, flush=True):
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
            except Exception:
                LOG.debug('virtual stream stop failed', exc_info=True)
            finally:
                try:
                    stream.close()
                except Exception:
                    LOG.debug('virtual stream close failed', exc_info=True)
        converter, self._converter = self._converter, None
        while True:
            try:
                packet = self._packets.get_nowait()
                if flush and converter is not None:
                    self._frame(converter.convert(packet))
            except queue.Empty:
                break
        if flush and converter is not None:
            self._frame(converter.finish())

    def _disconnect(self, detail, *, lost_audio=False):
        self._close(flush=not lost_audio)
        if not self._gap:
            self._event('gap_begin', message=detail)
            self._gap = True
        self._state('error', detail)
        self._event('device_error', message=detail)

    def start(self, sink):
        if self._sink is not None or self._stop.is_set():
            raise RuntimeError('source already started or stopped')
        self._sink = sink
        try:
            self._open()
        except Exception:
            self._sink = None
            raise
        self._event('source_started', rate=self.rate, channels=self.channels)
        self._thread = threading.Thread(target=self._run, daemon=True, name='monterey-loopback')
        self._thread.start()

    def _run(self):
        retry_at = 0.0
        try:
            while not self._stop.is_set():
                if self._paused.is_set():
                    if self._stream is not None:
                        self._disconnect('采集已暂停')
                        self._state('paused', '采集已暂停')
                    self._stop.wait(0.05)
                    continue
                if self._stream is None:
                    if self.clock() < retry_at:
                        self._stop.wait(0.1)
                        continue
                    try:
                        self._overflow.clear()
                        self._open()
                        self._reconnects += 1
                    except Exception as exc:
                        self._state('error', str(exc))
                        retry_at = self.clock() + self.check_interval
                        continue
                try:
                    stream, converter = self._stream, self._converter
                    if stream is None or converter is None:
                        continue
                    if self._overflow.is_set():
                        self._overflow.clear()
                        raise RuntimeError('音频缓冲中断，正在重新连接虚拟设备')
                    if self.clock() >= self._next_check:
                        route = self.readiness()
                        if self._key(route) != self._route_key:
                            raise RuntimeError('音频设备已变化，正在重新检测')
                        if not stream.active or self.clock() - self._last_audio > 3:
                            raise RuntimeError('虚拟音频设备已停止提供数据，正在重连')
                        self._next_check = self.clock() + self.check_interval
                    packet = self._packets.get(timeout=0.05)
                    if not self._paused.is_set():
                        self._frame(converter.convert(packet))
                except queue.Empty:
                    continue
                except Exception as exc:
                    self._disconnect(str(exc), lost_audio=True)
                    retry_at = self.clock() + self.check_interval
        finally:
            self._close()
            self._state('stopped', '采集已停止')
            self._event('source_stopped')

    def pause(self):
        self._paused.set()

    def resume(self):
        self._paused.clear()

    def stop(self):
        self._stop.set()
        self.join(5)

    def join(self, timeout=None):
        if self._thread is not None:
            self._thread.join(timeout)

    def stats(self):
        with self._status_lock:
            return dict(self._status)
