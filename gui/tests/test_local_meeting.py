"""ByteView log parsing, startup replay and local presence review."""
import os
import tempfile
import time
import unittest
from datetime import date, datetime
from pathlib import Path

from gui.local_meeting import (FALCON_EVENT_PREFIX, RTC_EVENT_PREFIX, ByteViewLogWatcher,
                               LocalMeetingPresence, _LineTail)

DAY = date(2026, 12, 28)
ROOM = '7723756209014131695'
ROOM2 = '7723756209014131696'
UID = '12345'
SID1 = 'a' * 32
SID2 = 'b' * 32
JOINED = {'state': 'joined', 'meeting_id': ROOM, 'reason': 'joined', 'detail': None}


def sdk_join(stamp, room=ROOM, uid=UID, sid=SID1):
    return (f'{stamp}[RTCRoom][I][123](rtc_room.cc:45): OnSignalingJoinRoomAck: '
            f'room_id:{room}, user_id:{uid}, session_id:{sid}, ack.code:200,'
            ).encode()


def sdk_leave(stamp, room=ROOM, uid=UID, sid=SID1):
    return (f'{stamp}[RTCRoom][I][123](rtc_room.cc:45): LeaveRoom: '
            f'room_id:{room}, user_id:{uid}, session_id:{sid}').encode()


def sdk_unkeyed_leave(stamp, room=ROOM):
    return (f'{stamp}[RTCRoom][I][20161907](rtc_room.cc:397): LeaveRoom: '
            f'room_id:{room}, user_id:, session_id:').encode()


def sdk_stat(stamp, n=0):
    return (f'{stamp}[RTCRoom][I][123](rtc_room.cc:777): SendVideoStat: bytes={n}, '
            f'packets={n}, rtt=20, loss=0, jitter=1, bw=1000').encode()


def falcon_join(stamp, room=ROOM, uid=UID):
    return (f'{stamp} - 123 - I - [BYTEVIEW-BYTERTC]: '
            f'JoinRoom roomID:{room} uid:{uid}').encode()


def falcon_success(stamp, room=ROOM, uid=UID):
    return (f'{stamp} - 123 - I - [BYTEVIEW-BYTERTC]: join-work-flow: '
            f'onRoomStateChanged: onJoinChannelSuccess room_id: {room}, '
            f'uid: {uid},').encode()


def falcon_leave(stamp):
    return (f'{stamp} - 123 - I - [BYTEVIEW-BYTERTC]: '
            f'join-work-flow:leaveRoom').encode()


def falcon_detail(stamp, detail):
    return (f'{stamp} - 123 - I - [BYTEVIEW-BYTERTC]: {detail}').encode()


def falcon_stat(stamp, n=0):
    return (f'{stamp} - 123 - I - [BYTEVIEW-BYTERTC]: rtc-stats: fps={n}, '
            f'kbps=100, rtt=20, loss=0, jitter=1').encode()


def append(path, data):
    with Path(path).open('ab') as stream:
        stream.write(data)


def tail_kind(layer, leftover):
    prefixes = RTC_EVENT_PREFIX if layer == 'rtc' else FALCON_EVENT_PREFIX
    return _LineTail(Path('unused'), layer, prefixes, leftover=leftover).tail_kind()


class LogFixture:
    def __init__(self, root, day=DAY):
        self.root = Path(root)
        self.day = day
        self.sdk_dir = self.root / 'rtc-sdk'
        self.sdk_dir.mkdir(parents=True, exist_ok=True)
        self.falcon = self.root / f'byteview-PCSDK-FALCON_{day}.log'

    def sdk(self, name, lines, append=False):
        path = self.sdk_dir / f'{self.day}_{name}_rtclog.log'
        data = b'\n'.join(lines) + (b'\n' if lines else b'')
        with path.open('ab' if append else 'wb') as stream:
            stream.write(data)
        return path

    def falcon_lines(self, lines, append=False):
        data = b'\n'.join(lines) + (b'\n' if lines else b'')
        with self.falcon.open('ab' if append else 'wb') as stream:
            stream.write(data)

    def both_join(self, stamp_sdk, stamp_falcon, room=ROOM, sid=SID1,
                  name='103000'):
        self.sdk(name, [sdk_join(stamp_sdk, room=room, sid=sid), b''][:1],
                 append=name == 'append')
        self.falcon_lines([falcon_join(stamp_falcon, room=room),
                           falcon_success(stamp_falcon, room=room)], append=True)


class LogFixtureTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.fx = LogFixture(self.temp.name)
        self.sdk = self.fx.sdk_dir / f'{DAY}_103000_rtclog.log'

    def watcher(self):
        return ByteViewLogWatcher(self.fx.root, day_provider=lambda: DAY)

    def joined_watcher(self):
        self.fx.sdk('103000', [sdk_join('10:30:40.000')])
        self.fx.falcon_lines([falcon_join('10:30:40.100'),
                              falcon_success('10:30:40.200')])
        watcher = self.watcher()
        self.assertEqual(watcher.refresh(), JOINED)
        return watcher


class WatcherTests(LogFixtureTestCase):
    def test_missing_directory_and_empty_logs_are_unknown(self):
        watcher = ByteViewLogWatcher(Path(self.temp.name) / 'missing',
                                     day_provider=lambda: DAY)
        self.assertEqual(watcher.refresh()['state'], 'unknown')
        self.assertEqual(watcher.refresh()['reason'], 'log_missing')
        self.assertEqual(self.watcher().refresh()['state'], 'unknown')

    def test_two_layers_recover_unique_candidate_across_rotated_files(self):
        self.fx.sdk('103000', [sdk_join('10:30:40.000')])
        self.fx.sdk('104000', [falcon_leave('10:41:00.000')[:0] or b'noop'])
        self.fx.falcon_lines([falcon_join('10:30:40.100'),
                              falcon_success('10:30:40.200')])
        state = self.watcher().refresh()
        self.assertEqual(state, JOINED)

    def test_only_latest_sdk_file_is_not_enough(self):
        self.fx.sdk('103000', [sdk_join('10:30:40.000')])
        self.fx.sdk('104000', [falcon_leave('10:41:00.000')[:0] or b'other'])
        self.fx.falcon_lines([falcon_join('10:30:40.100'),
                              falcon_success('10:30:40.200')])
        self.assertEqual(self.watcher().refresh()['state'], 'joined')

    def test_leave_in_both_layers_is_left(self):
        self.fx.sdk('103000', [sdk_join('10:30:40.000'),
                               sdk_leave('10:41:00.000')])
        self.fx.falcon_lines([falcon_join('10:30:40.100'),
                              falcon_success('10:30:40.200'),
                              falcon_leave('10:41:00.300')])
        self.assertEqual(self.watcher().refresh()['state'], 'left')

    def test_only_one_layer_leave_or_mismatch_is_unknown(self):
        self.fx.sdk('103000', [sdk_join('10:30:40.000'),
                               sdk_leave('10:41:00.000')])
        self.fx.falcon_lines([falcon_join('10:30:40.100'),
                              falcon_success('10:30:40.200')])
        self.assertEqual(self.watcher().refresh()['state'], 'unknown')
        self.fx.sdk('103000', [sdk_join('10:30:40.000')])
        self.fx.falcon_lines([falcon_join('10:30:40.100'),
                              falcon_success('10:30:40.200'),
                              falcon_leave('10:41:00.300')])
        self.assertEqual(self.watcher().refresh()['state'], 'unknown')

    def test_success_timestamp_must_be_within_one_second(self):
        self.fx.sdk('103000', [sdk_join('10:30:40.000')])
        self.fx.falcon_lines([falcon_join('10:30:40.100'),
                              falcon_success('10:30:41.100')])
        self.assertEqual(self.watcher().refresh()['state'], 'unknown')
        self.fx.falcon_lines([falcon_join('10:30:40.100'),
                              falcon_success('10:30:40.900')])
        self.assertEqual(self.watcher().refresh()['state'], 'joined')

    def test_conflicting_cycles_and_different_room_are_unknown(self):
        self.fx.sdk('103000', [sdk_join('10:30:40.000'),
                               sdk_join('10:30:45.000', room=ROOM2, sid=SID2)])
        self.fx.falcon_lines([falcon_join('10:30:40.100'),
                              falcon_success('10:30:40.200')])
        self.assertEqual(self.watcher().refresh()['state'], 'unknown')
        self.fx.sdk('103000', [sdk_join('10:30:40.000')])
        self.fx.falcon_lines([falcon_join('10:30:40.100', room=ROOM2),
                              falcon_success('10:30:40.200', room=ROOM2)])
        self.assertEqual(self.watcher().refresh()['state'], 'unknown')

    def test_same_room_rejoin_is_new_cycle_and_old_leave_does_not_clear(self):
        self.fx.sdk('103000', [
            sdk_join('10:30:40.000'),
            sdk_leave('10:40:00.000'),
            sdk_join('10:50:30.000', sid=SID2),
        ])
        self.fx.falcon_lines([
            falcon_join('10:30:40.100'), falcon_success('10:30:40.200'),
            falcon_leave('10:40:00.300'),
            falcon_join('10:50:30.100'), falcon_success('10:50:30.200'),
        ])
        self.assertEqual(self.watcher().refresh()['state'], 'joined')

    def test_old_cycle_late_leave_does_not_clear_new_cycle(self):
        self.fx.sdk('103000', [
            sdk_join('10:50:30.000', sid=SID2),
            sdk_leave('10:51:00.000', sid=SID1),
        ])
        self.fx.falcon_lines([
            falcon_join('10:50:30.100'), falcon_success('10:50:30.200'),
        ])
        self.assertEqual(self.watcher().refresh()['state'], 'joined')

    def test_partial_and_ignored_evidence_stay_unknown(self):
        self.fx.sdk('103000', [sdk_join('10:30:40.000')])
        self.fx.falcon_lines([falcon_join('10:30:40.100'),
                              falcon_success('10:30:40.200')])
        watcher = self.watcher()
        self.assertEqual(watcher.refresh()['state'], 'joined')
        with self.fx.falcon.open('ab') as stream:
            stream.write(b'10:31:00.000 - 123 - I - [BYTEVIEW-BYTERTC]: join')
        self.assertEqual(watcher.refresh()['state'], 'unknown')

    def test_unkeyed_leave_with_empty_fields_does_not_gap(self):
        self.fx.sdk('103000', [
            sdk_unkeyed_leave('10:20:00.000'),
            sdk_join('10:30:40.000'),
        ])
        self.fx.falcon_lines([falcon_join('10:30:40.100'),
                              falcon_success('10:30:40.200')])
        watcher = self.watcher()
        self.assertEqual(watcher.refresh()['state'], 'joined')
        self.fx.sdk('103000', [sdk_unkeyed_leave('15:41:47.770')], append=True)
        self.assertEqual(watcher.refresh(), JOINED)

    def test_truncation_and_removed_files_reset_to_unknown(self):
        sdk = self.fx.sdk('103000', [sdk_join('10:30:40.000')])
        self.fx.falcon_lines([falcon_join('10:30:40.100'),
                              falcon_success('10:30:40.200')])
        watcher = self.watcher()
        self.assertEqual(watcher.refresh()['state'], 'joined')
        sdk.write_bytes(b'')
        self.assertEqual(watcher.refresh()['state'], 'unknown')
        self.fx.falcon.unlink()
        self.assertEqual(watcher.refresh()['state'], 'unknown')

    def test_new_events_are_tailed_incrementally(self):
        self.fx.sdk('103000', [sdk_join('10:30:40.000')])
        self.fx.falcon_lines([falcon_join('10:30:40.100'),
                              falcon_success('10:30:40.200')])
        watcher = self.watcher()
        self.assertEqual(watcher.refresh()['state'], 'joined')
        self.fx.sdk('103000', [sdk_leave('10:41:00.000')], append=True)
        self.assertEqual(watcher.refresh()['state'], 'unknown')
        self.fx.falcon_lines([falcon_leave('10:41:00.200')], append=True)
        self.assertEqual(watcher.refresh()['state'], 'left')

    def test_cross_day_rotation_keeps_active_cycle(self):
        prev = date(2026, 12, 27)
        prev_sdk = self.fx.sdk_dir / f'{prev}_235000_rtclog.log'
        prev_sdk.write_bytes(sdk_join('23:55:00.000') + b'\n')
        prev_falcon = self.fx.root / f'byteview-PCSDK-FALCON_{prev}.log'
        prev_falcon.write_bytes(
            falcon_join('23:55:00.100') + b'\n' +
            falcon_success('23:55:00.200') + b'\n')
        watcher = ByteViewLogWatcher(self.fx.root, day_provider=lambda: DAY)
        self.assertEqual(watcher.refresh()['state'], 'joined')
        next_falcon = self.fx.root / f'byteview-PCSDK-FALCON_{DAY}.log'
        next_sdk = self.fx.sdk_dir / f'{DAY}_000500_rtclog.log'
        next_sdk.write_bytes(sdk_leave('00:05:00.000') + b'\n')
        next_falcon.write_bytes(falcon_leave('00:05:00.200') + b'\n')
        self.assertEqual(watcher.refresh()['state'], 'left')
        self.assertIsNotNone(prev)


class PartialTailTests(LogFixtureTestCase):
    def gap(self, detail):
        return {'state': 'unknown', 'meeting_id': None, 'reason': 'log_gap',
                'detail': detail}

    def scripted_watcher(self):
        clock = {'now': 0.0}
        pending = []

        def sleep(delay):
            clock['now'] += delay
            if pending:
                pending.pop(0)()

        watcher = ByteViewLogWatcher(
            self.fx.root, day_provider=lambda: DAY, tail_grace=0.05,
            tail_step=0.01, clock=lambda: clock['now'], sleep=sleep)
        return watcher, clock, pending

    def joined_scripted(self):
        self.fx.sdk('103000', [sdk_join('10:30:40.000')])
        self.fx.falcon_lines([falcon_join('10:30:40.100'),
                              falcon_success('10:30:40.200')])
        watcher, clock, pending = self.scripted_watcher()
        self.assertEqual(watcher.refresh(), JOINED)
        return watcher, clock, pending

    def test_every_prefix_of_a_meeting_line_stays_suspect(self):
        rtc_lines = [sdk_join('10:30:40.000'), sdk_leave('10:41:00.000'),
                     sdk_unkeyed_leave('10:41:00.000')]
        falcon_lines = [
            falcon_join('10:30:40.100'), falcon_success('10:30:40.200'),
            falcon_leave('10:41:00.300'),
            falcon_detail('10:41:00.300', 'entry auto RTCStreamManager::LeaveRoom(1)'),
            falcon_detail('10:41:00.300', 'CursorShareWrapper::onLeaveChannel'),
            falcon_detail('10:41:00.300', 'EventHandler::onRoomStateChange 1'),
            falcon_detail('10:41:00.300', 'entry void falcon::MeetingLogic::DestroyRtc()'),
        ]
        for layer, lines in (('rtc', rtc_lines), ('falcon', falcon_lines)):
            for line in lines:
                self.assertIsNone(tail_kind(layer, line[:11]))
                for size in range(12, len(line) + 1):
                    self.assertEqual(tail_kind(layer, line[:size]), 'suspect',
                                     (layer, size, line[:size]))

    def test_short_meeting_prefixes_stay_suspect(self):
        rtc_prefixes = [
            b'', b'[', b'[RTCRoom][I][', b'[RTCRoom][I][12',
            b'[RTCRoom][I][123](rtc_room.cc:45): ',
            b'[RTCRoom][I][123](rtc_room.cc:45): Lea',
            b'[RTCRoom][I][123](rtc_room.cc:45): OnSignalingJoinRoomAck: '
            b'room_id:1, user_id:2, session_id:',
        ]
        for prefix in rtc_prefixes:
            self.assertEqual(tail_kind('rtc', b'10:31:00.000' + prefix), 'suspect', prefix)
        falcon_prefixes = [
            b'', b' - ', b' - 123', b' - 123 - ', b' - 123 - I',
            b' - 123 - I - [BYTEVIEW-BYTERTC]: ',
            b' - 123 - I - [BYTEVIEW-BYTERTC]: join',
            b' - 123 - I - [BYTEVIEW-BYTERTC]: JoinRoom ro',
            b' - 123 - I - [BYTEVIEW-BYTERTC]: join-work-flow: onRoomStateChanged: onJoinCh',
            b' - 123 - I - [BYTEVIEW-BYTERTC]: entry ',
            b' - 123 - I - [BYTEVIEW-BYTERTC]: entry auto RTCStreamManager::Leave',
            b' - 123 - I - [BYTEVIEW-BYTERTC]: entry void falcon::MeetingLogic::Des',
            b' - 123 - I - [BYTEVIEW-BYTERTC]: EventHandler::onRoomStateChan',
            b' - 123 - I - [BYTEVIEW-BYTERTC]: CursorShareWrapper::onLeaveChan',
        ]
        for prefix in falcon_prefixes:
            self.assertEqual(tail_kind('falcon', b'10:31:00.000' + prefix), 'suspect', prefix)

    def test_unrelated_tails_are_ordinary(self):
        rtc_tails = [
            b'[RTCRoom][W][123](rtc_room.cc:45): LeaveRoom: room_id:1, user_id:2, session_id:abc',
            b'[RTCRoom][E][123](rtc_room.cc:45): OnSignalingJoinRoomAck: room_id:1',
            b'[RTCEngine][I][123](rtc_engine.cc:45): LeaveRoom: room_id:1',
            b'[RTCRoom][I][abc](rtc_room.cc:45): LeaveRoom: room_id:1',
            b'[RTCRoom][I][123](rtc_room.cc:45): OnSignalingPing',
            b'[RTCRoom][I][123](rtc_room.cc:45): LeaveRoomTimer',
            b'[RTCRoom][I][123](rtc_room.cc:45): OnSignalingJoinRoomAckX: room_id:1',
        ]
        for tail in rtc_tails:
            self.assertEqual(tail_kind('rtc', b'10:31:00.000' + tail), 'ordinary', tail)
        falcon_tails = [
            b' - 123 - I - [BYTEVIEW-OTHER]: join-work-flow:leaveRoom',
            b' - 123 - I - [BYTEVIEW-BYTERTC]: rtc-stats: join-work-flow:leaveRoom',
            b' - 123 - I - [BYTEVIEW-BYTERTC]: join-work-flow: onRoomStateChangedX',
            b' - 123 - I - [BYTEVIEW-BYTERTC]: JoinRoomX roomID:1',
            b' - 123 - I - [BYTEVIEW-BYTERTC]: entry auto RTCStreamManager::LeaveRoomX',
            b' - 123 - I - [BYTEVIEW-BYTERTC]: EventHandler::onRoomStateChanged',
            b' - 123 - - - [BYTEVIEW-BYTERTC]: JoinRoom roomID:1',
            b' -  - 1 - I - [BYTEVIEW-BYTERTC]: JoinRoom roomID:1',
        ]
        for tail in falcon_tails:
            self.assertEqual(tail_kind('falcon', b'10:31:00.000' + tail), 'ordinary', tail)
        self.assertEqual(tail_kind('rtc', b''), None)
        self.assertEqual(tail_kind('falcon', b'10:31'), None)
        self.assertEqual(tail_kind('rtc', b'12x:31:00.000[RTCRoom][I]['), None)

    def test_ordinary_tail_is_held_without_gap_and_consumed_once(self):
        watcher = self.joined_watcher()
        line = sdk_stat('10:31:00.000', 7)
        append(self.sdk, line[:-2])
        self.assertEqual(watcher.refresh(), JOINED)
        append(self.sdk, line[-2:] + b'\n')
        self.assertEqual(watcher.refresh(), JOINED)
        tail = watcher._sdk_tails[self.sdk]
        self.assertEqual((tail.offset, tail.leftover), (self.sdk.stat().st_size, b''))

        stat = falcon_stat('10:31:00.500', 9)
        append(self.fx.falcon, stat[:-5])
        self.assertEqual(watcher.refresh(), JOINED)
        append(self.fx.falcon, stat[-5:] + b'\n')
        self.assertEqual(watcher.refresh(), JOINED)

        append(self.sdk, sdk_leave('10:41:00.000') + b'\n')
        state = watcher.refresh()
        self.assertEqual((state['state'], state['reason']), ('unknown', 'no_active_cycle'))
        append(self.fx.falcon, falcon_leave('10:41:00.300') + b'\n')
        self.assertEqual(watcher.refresh()['state'], 'left')

    def test_ordinary_tail_written_over_several_rounds(self):
        watcher = self.joined_watcher()
        line = sdk_stat('10:31:00.000', 3) + b'\n'
        previous = 0
        for cut in (49, 60, len(line) - 1, len(line)):
            append(self.sdk, line[previous:cut])
            previous = cut
            self.assertEqual(watcher.refresh(), JOINED, cut)
        self.assertEqual(watcher._sdk_tails[self.sdk].offset, self.sdk.stat().st_size)
        for size in (13, 14, 48):
            self.assertEqual(tail_kind('rtc', line[:size]), 'suspect', size)

    def test_crlf_lines_and_partial_crlf_tail(self):
        append(self.sdk, sdk_join('10:30:40.000') + b'\r\n')
        append(self.fx.falcon, falcon_join('10:30:40.100') + b'\r\n' +
               falcon_success('10:30:40.200') + b'\r\n')
        watcher = self.watcher()
        self.assertEqual(watcher.refresh(), JOINED)
        append(self.sdk, sdk_stat('10:31:00.000') + b'\r')
        append(self.fx.falcon, falcon_stat('10:31:00.500') + b'\r')
        self.assertEqual(watcher.refresh(), JOINED)
        append(self.sdk, b'\n')
        append(self.fx.falcon, b'\n')
        self.assertEqual(watcher.refresh(), JOINED)
        append(self.sdk, sdk_leave('10:41:00.000') + b'\r\n')
        append(self.fx.falcon, falcon_leave('10:41:00.300') + b'\r\n')
        self.assertEqual(watcher.refresh()['state'], 'left')

    def test_suspected_leave_tail_stays_conservative_until_newline(self):
        watcher = self.joined_watcher()
        leave = sdk_leave('10:41:00.000')
        append(self.sdk, leave[:-2])
        self.assertEqual(watcher.refresh(), self.gap('rtc_suspect_tail'))
        self.assertEqual(watcher.refresh(), self.gap('rtc_suspect_tail'))
        append(self.sdk, leave[-2:] + b'\n')
        state = watcher.refresh()
        self.assertEqual((state['state'], state['reason'], state['detail']),
                         ('unknown', 'no_active_cycle', None))
        falcon = falcon_leave('10:41:00.300')
        append(self.fx.falcon, falcon[:-4])
        self.assertEqual(watcher.refresh(), self.gap('falcon_suspect_tail'))
        append(self.fx.falcon, falcon[-4:] + b'\n')
        self.assertEqual(watcher.refresh(), {'state': 'left', 'meeting_id': None,
                                             'reason': 'left', 'detail': None})

    def test_bad_stamp_and_ignored_ack_report_detail(self):
        watcher = self.joined_watcher()
        append(self.sdk, sdk_leave('99:99:00.000') + b'\n')
        self.assertEqual(watcher.refresh(), self.gap('rtc_incomplete'))
        self.assertEqual(watcher.refresh(), JOINED)
        append(self.sdk, sdk_join('10:50:00.000', room=ROOM2, uid='', sid=SID2) + b'\n')
        self.assertEqual(watcher.refresh(), self.gap('rtc_ignored_ack'))
        self.assertEqual(watcher.refresh(), JOINED)

    def test_truncation_and_vanished_file_report_layer(self):
        watcher = self.joined_watcher()
        self.sdk.write_bytes(b'')
        self.assertEqual(watcher.refresh(), self.gap('rtc_truncated'))
        state = watcher.refresh()
        self.assertEqual((state['state'], state['reason']), ('unknown', 'no_active_cycle'))
        self.sdk.write_bytes(sdk_join('10:30:40.000') + b'\n')
        self.assertEqual(watcher.refresh(), JOINED)
        self.fx.falcon.unlink()
        self.assertEqual(watcher.refresh(), self.gap('falcon_file_gone'))
        state = watcher.refresh()
        self.assertEqual((state['state'], state['reason']), ('unknown', 'layer_mismatch'))

    def test_same_day_rotation_with_ordinary_tail_keeps_joined(self):
        watcher = self.joined_watcher()
        stat = sdk_stat('10:40:00.000')
        append(self.sdk, stat[:-3])
        next_sdk = self.fx.sdk_dir / f'{DAY}_104000_rtclog.log'
        next_sdk.write_bytes(sdk_stat('10:41:00.000') + b'\n')
        self.assertEqual(watcher.refresh(), JOINED)
        append(self.sdk, stat[-3:] + b'\n')
        append(next_sdk, sdk_leave('10:50:00.000') + b'\n')
        append(self.fx.falcon, falcon_leave('10:50:00.300') + b'\n')
        self.assertEqual(watcher.refresh()['state'], 'left')

    def test_cross_day_rotation_with_ordinary_tails(self):
        prev = date(2026, 12, 27)
        prev_sdk = self.fx.sdk_dir / f'{prev}_235000_rtclog.log'
        prev_falcon = self.fx.root / f'byteview-PCSDK-FALCON_{prev}.log'
        prev_sdk.write_bytes(sdk_join('23:55:00.000') + b'\n' + sdk_stat('23:59:00.000')[:-4])
        prev_falcon.write_bytes(falcon_join('23:55:00.100') + b'\n' +
                                falcon_success('23:55:00.200') + b'\n' +
                                falcon_stat('23:59:00.500')[:-2])
        watcher = self.watcher()
        self.assertEqual(watcher.refresh(), JOINED)
        self.assertEqual(watcher.refresh(), JOINED)
        append(prev_sdk, sdk_stat('23:59:00.000')[-4:] + b'\n')
        append(prev_falcon, falcon_stat('23:59:00.500')[-2:] + b'\n')
        self.fx.sdk('000500', [sdk_stat('00:01:00.000')])
        self.fx.falcon_lines([falcon_stat('00:01:00.000')])
        self.assertEqual(watcher.refresh(), JOINED)
        self.fx.sdk('000500', [sdk_leave('00:05:00.000')], append=True)
        self.fx.falcon_lines([falcon_leave('00:05:00.200')], append=True)
        self.assertEqual(watcher.refresh()['state'], 'left')

    def test_common_header_completed_as_ordinary_in_same_round(self):
        watcher, clock, pending = self.joined_scripted()
        line = falcon_stat('10:31:00.000', 5)
        header = line[:len(b'10:31:00.000 - 123 - I - [BYTEVIEW-BYTERTC]: ')]
        append(self.fx.falcon, header)
        pending.append(lambda: append(self.fx.falcon, line[len(header):] + b'\n'))
        with self.assertLogs('gui.local_meeting', level='INFO') as captured:
            self.assertEqual(watcher.refresh(), JOINED)
        events = parse_events(captured.records, 2)
        self.assertEqual([event for event, _ in events],
                         ['tail_suspect', 'tail_resolved'])
        self.assertEqual((events[0][1]['layer'], events[0][1]['stage']),
                         ('falcon', 'common_header'))
        self.assertEqual((events[1][1]['outcome'], events[1][1]['review_reset'],
                          events[1][1]['fill_ms']), ('ordinary', 'False', '10'))
        self.assertEqual(events[0][1]['seq'], events[1][1]['tail_seq'])
        self.assertEqual(watcher._falcon_tails[self.fx.falcon].leftover, b'')

    def test_event_prefix_completed_as_leave_in_same_round(self):
        watcher, clock, pending = self.joined_scripted()
        append(self.sdk, sdk_leave('10:41:00.000') + b'\n')
        leave = falcon_leave('10:41:00.300')
        split = len(b'10:41:00.300 - 123 - I - [BYTEVIEW-BYTERTC]: join-work-flow:lea')
        append(self.fx.falcon, leave[:split])
        pending.append(lambda: append(self.fx.falcon, leave[split:] + b'\n'))
        with self.assertLogs('gui.local_meeting', level='INFO') as captured:
            state = watcher.refresh()
        self.assertEqual(state, {'state': 'left', 'meeting_id': None,
                                 'reason': 'left', 'detail': None})
        events = parse_events(captured.records, 2)
        self.assertEqual((events[0][1]['stage'], events[0][1]['layer']),
                         ('event_prefix', 'falcon'))
        self.assertEqual((events[1][1]['outcome'], events[1][1]['review_reset']),
                         ('leave', 'True'))

    def test_rtc_leave_prefix_completed_in_same_round(self):
        watcher, clock, pending = self.joined_scripted()
        append(self.fx.falcon, falcon_leave('10:41:00.300') + b'\n')
        leave = sdk_leave('10:41:00.000')
        split = len(b'10:41:00.000[RTCRoom][I][123](rtc_room.cc:45): Lea')
        append(self.sdk, leave[:split])
        pending.append(lambda: append(self.sdk, leave[split:] + b'\n'))
        with self.assertLogs('gui.local_meeting', level='INFO') as captured:
            state = watcher.refresh()
        self.assertEqual(state, {'state': 'left', 'meeting_id': None,
                                 'reason': 'left', 'detail': None})
        events = parse_events(captured.records, 2)
        self.assertEqual((events[0][1]['layer'], events[0][1]['stage']),
                         ('rtc', 'event_prefix'))
        self.assertEqual((events[1][1]['outcome'], events[1][1]['review_reset']),
                         ('leave', 'True'))

    def test_other_meeting_event_completion_stays_conservative(self):
        watcher, clock, pending = self.joined_scripted()
        line = falcon_join('10:50:00.100', room=ROOM2)
        split = line.index(b'ro')
        append(self.fx.falcon, line[:split])
        pending.append(lambda: append(self.fx.falcon, line[split:] + b'\n'))
        with self.assertLogs('gui.local_meeting', level='INFO') as captured:
            state = watcher.refresh()
        self.assertEqual((state['state'], state['reason']), ('unknown', 'layer_mismatch'))
        events = parse_events(captured.records, 2)
        self.assertEqual((events[0][1]['stage'], events[1][1]['outcome'],
                          events[1][1]['review_reset']),
                         ('event_prefix', 'other_meeting', 'True'))

    def test_unresolved_suspect_logs_once_and_recovers_later(self):
        watcher, clock, pending = self.joined_scripted()
        leave = falcon_leave('10:41:00.300')
        append(self.fx.falcon, leave[:-4])
        with self.assertLogs('gui.local_meeting', level='INFO') as captured:
            self.assertEqual(watcher.refresh(), self.gap('falcon_suspect_tail'))
            self.assertEqual(watcher.refresh(), self.gap('falcon_suspect_tail'))
        events = parse_events(captured.records, 2)
        self.assertEqual([event for event, _ in events],
                         ['tail_suspect', 'tail_resolved'])
        self.assertEqual((events[0][1]['stage'], events[1][1]['outcome'],
                          events[1][1]['review_reset']),
                         ('event_prefix', 'unresolved', 'True'))
        self.assertEqual(events[0][1]['seq'], events[1][1]['tail_seq'])
        with self.assertLogs('gui.local_meeting', level='INFO') as captured:
            append(self.fx.falcon, leave[-4:] + b'\n')
            self.assertEqual(watcher.refresh()['state'], 'unknown')
        events = parse_events(captured.records, 2)
        self.assertEqual([(event, fields.get('outcome')) for event, fields in events],
                         [('tail_resolved', 'leave')])

    def test_truncation_and_read_failure_during_reread_stay_conservative(self):
        watcher, clock, pending = self.joined_scripted()
        leave = falcon_leave('10:41:00.300')
        append(self.fx.falcon, leave[:-4])

        def truncate():
            self.fx.falcon.write_bytes(b'')

        pending.append(truncate)
        self.assertEqual(watcher.refresh(), self.gap('falcon_truncated'))

        watcher, clock, pending = self.joined_scripted()
        append(self.fx.falcon, leave[:-4])

        def unreadable():
            self.fx.falcon.unlink()

        pending.append(unreadable)
        self.assertEqual(watcher.refresh(), self.gap('falcon_suspect_tail'))
        self.assertEqual(watcher.refresh(), self.gap('falcon_file_gone'))

    def test_suspect_tail_completion_with_following_leave_stops(self):
        watcher, clock, pending = self.joined_scripted()
        append(self.sdk, sdk_leave('10:41:00.000') + b'\n')
        stat = falcon_stat('10:41:00.000')
        header = stat[:len(b'10:41:00.000 - 123 - I - [BYTEVIEW-BYTERTC]: ')]
        append(self.fx.falcon, header)

        def finish():
            append(self.fx.falcon, stat[len(header):] + b'\n' +
                   falcon_leave('10:41:00.300') + b'\n')

        pending.append(finish)
        self.assertEqual(watcher.refresh(), {'state': 'left', 'meeting_id': None,
                                             'reason': 'left', 'detail': None})

    def test_same_day_rotation_while_tail_suspect(self):
        watcher, clock, pending = self.joined_scripted()
        stat = sdk_stat('10:40:00.000')
        header = stat[:len(b'10:40:00.000[RTCRoom][I][123](rtc_room.cc:45): ')]
        append(self.sdk, header)

        def rotate():
            append(self.sdk, stat[len(header):] + b'\n')
            next_sdk = self.fx.sdk_dir / f'{DAY}_104000_rtclog.log'
            next_sdk.write_bytes(sdk_stat('10:41:00.000') + b'\n')

        pending.append(rotate)
        self.assertEqual(watcher.refresh(), JOINED)
        self.assertEqual(watcher._sdk_tails[self.sdk].leftover, b'')


class PresenceReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.fx = LogFixture(self.temp.name)
        self.now = 100.0
        self.changes = []

    def presence(self, **extra):
        return LocalMeetingPresence(
            log_root=self.fx.root, day_provider=lambda: DAY,
            clock=lambda: self.now, review_seconds=3.0,
            on_change=self.changes.append, **extra)

    def joined_logs(self):
        self.fx.sdk('103000', [sdk_join('10:30:40.000')])
        self.fx.falcon_lines([falcon_join('10:30:40.100'),
                              falcon_success('10:30:40.200')])

    def test_joined_waits_for_review_window(self):
        self.joined_logs()
        presence = self.presence()
        presence.start()
        self.addCleanup(presence.stop)
        presence.poll_once()
        self.assertEqual(presence.snapshot()['state'], 'unknown')
        self.now += 2.9
        presence.poll_once()
        self.assertEqual(presence.snapshot()['state'], 'unknown')
        self.now += 0.2
        presence.poll_once()
        self.assertEqual(presence.snapshot()['state'], 'joined')
        self.assertEqual(presence.snapshot()['meeting_id'], ROOM)
        self.assertEqual(self.changes[-1]['state'], 'joined')

    def test_explicit_leave_publishes_immediately(self):
        self.joined_logs()
        presence = self.presence()
        presence.poll_once()
        self.fx.sdk('103000', [sdk_leave('10:41:00.000')], append=True)
        self.fx.falcon_lines([falcon_leave('10:41:00.200')], append=True)
        presence.poll_once()
        self.assertEqual(presence.snapshot()['state'], 'left')
        presence.poll_once()
        self.assertEqual(presence.snapshot()['state'], 'left')

    def test_unknown_does_not_publish_joined_without_evidence(self):
        presence = self.presence()
        presence.poll_once()
        self.assertEqual(presence.snapshot()['state'], 'unknown')

    def test_ordinary_tail_neither_degrades_joined_nor_restarts_review(self):
        self.joined_logs()
        sdk_path = self.fx.sdk_dir / f'{DAY}_103000_rtclog.log'
        presence = self.presence()
        presence.poll_once()
        self.now += 1.0
        append(self.fx.falcon, falcon_stat('10:31:00.000')[:-3])
        presence.poll_once()
        self.now += 2.1
        self.assertEqual(presence.poll_once(), JOINED)
        append(self.fx.falcon, falcon_stat('10:31:00.000')[-3:] + b'\n')
        append(sdk_path, sdk_stat('10:31:01.000')[:-1])
        self.assertEqual(presence.poll_once(), JOINED)
        self.assertEqual([item['state'] for item in self.changes], ['joined'])
        append(sdk_path, sdk_stat('10:31:01.000')[-1:] + b'\n')

        leave = sdk_leave('10:41:00.000')
        append(sdk_path, leave[:-2])
        state = presence.poll_once()
        self.assertEqual((state['state'], state['reason'], state['detail']),
                         ('unknown', 'log_gap', 'rtc_suspect_tail'))
        append(sdk_path, leave[-2:] + b'\n')
        presence.poll_once()
        append(self.fx.falcon, falcon_leave('10:41:00.300') + b'\n')
        self.assertEqual(presence.poll_once()['state'], 'left')
        self.assertEqual([item['state'] for item in self.changes],
                         ['joined', 'unknown', 'unknown', 'left'])

    def test_ordinary_split_lines_during_review_keep_original_deadline(self):
        self.joined_logs()
        clock = {'now': 0.0}
        pending = []

        def sleep(delay):
            clock['now'] += delay
            if pending:
                pending.pop(0)()

        watcher = ByteViewLogWatcher(
            self.fx.root, day_provider=lambda: DAY, tail_grace=0.05,
            tail_step=0.01, clock=lambda: clock['now'], sleep=sleep)
        presence = LocalMeetingPresence(
            day_provider=lambda: DAY, clock=lambda: self.now,
            review_seconds=3.0, on_change=self.changes.append,
            watcher_factory=lambda: watcher)
        presence.poll_once()
        headers = []
        for index in range(3):
            line = falcon_stat(f'10:31:0{index}.000', index)
            header = line[:len(b'10:31:00.000 - 123 - I - [BYTEVIEW-BYTERTC]: ')]
            self.now += 0.5
            append(self.fx.falcon, header)
            pending.append(
                lambda rest=line[len(header):]: append(self.fx.falcon, rest + b'\n'))
            self.assertEqual(presence.poll_once()['state'], 'unknown')
            headers.append(header)
        self.now += 1.5
        self.assertEqual(presence.poll_once(), JOINED)
        self.assertEqual([item['state'] for item in self.changes], ['joined'])

    def test_unresolved_tail_resets_review_and_needs_full_review_again(self):
        self.joined_logs()
        clock = {'now': 0.0}
        watcher = ByteViewLogWatcher(
            self.fx.root, day_provider=lambda: DAY, tail_grace=0.0,
            clock=lambda: clock['now'], sleep=lambda _delay: None)
        presence = LocalMeetingPresence(
            day_provider=lambda: DAY, clock=lambda: self.now,
            review_seconds=3.0, on_change=self.changes.append,
            watcher_factory=lambda: watcher)
        self.now += 1.0
        presence.poll_once()
        self.assertEqual(presence.snapshot()['state'], 'unknown')
        line = falcon_stat('10:31:00.000')
        header = line[:len(b'10:31:00.000 - 123 - I - [BYTEVIEW-BYTERTC]: ')]
        append(self.fx.falcon, header)
        state = presence.poll_once()
        self.assertEqual((state['state'], state['reason'], state['detail']),
                         ('unknown', 'log_gap', 'falcon_suspect_tail'))
        append(self.fx.falcon, line[len(header):] + b'\n')
        self.now += 1.0
        self.assertEqual(presence.poll_once()['state'], 'unknown')
        self.now += 1.9
        self.assertEqual(presence.poll_once()['state'], 'unknown')
        self.now += 1.1
        self.assertEqual(presence.poll_once()['state'], 'joined')
        self.assertEqual(presence.snapshot(), JOINED)
        self.assertEqual([item['state'] for item in self.changes],
                         ['unknown', 'joined'])

    def test_watcher_factory_injection(self):
        class Watcher:
            calls = 0
            def refresh(self):
                Watcher.calls += 1
                return {'state': 'joined', 'meeting_id': ROOM, 'reason': 'joined'}
        watcher = Watcher()
        presence = LocalMeetingPresence(
            review_seconds=0, clock=lambda: self.now,
            watcher_factory=lambda: watcher)
        presence.start()
        self.addCleanup(presence.stop)
        import time
        deadline = time.monotonic() + 2
        while presence.snapshot()['state'] != 'joined' and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(presence.snapshot()['state'], 'joined')
        self.assertGreaterEqual(watcher.calls, 1)


def parse_events(records, event_index):
    parsed = []
    for record in records:
        words = record.getMessage().split()
        fields = dict(item.split('=', 1) for item in words if '=' in item)
        parsed.append((words[event_index], fields))
    return parsed


class PresenceDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.fx = LogFixture(self.temp.name)
        self.sdk = self.fx.sdk_dir / f'{DAY}_103000_rtclog.log'
        self.now = 100.0
        self.changes = []
        self.presence = LocalMeetingPresence(
            log_root=self.fx.root, day_provider=lambda: DAY,
            clock=lambda: self.now, review_seconds=3.0,
            on_change=self.changes.append)

    def joined(self):
        self.fx.sdk('103000', [sdk_join('10:30:40.000')])
        self.fx.falcon_lines([falcon_join('10:30:40.100'),
                              falcon_success('10:30:40.200')])
        self.presence.poll_once()
        self.now += 3.0
        self.assertEqual(self.presence.poll_once(), JOINED)

    def assert_sanitised(self, records):
        text = '\n'.join(record.getMessage() for record in records)
        for secret in (ROOM, UID, SID1, self.temp.name, self.fx.falcon.name,
                       'RTCRoom', 'BYTEVIEW', 'rtclog'):
            self.assertNotIn(secret, text)

    def test_log_rebuilds_half_line_truncation_and_leave_in_order(self):
        with self.assertLogs('gui.local_meeting', level='INFO') as captured:
            self.joined()
            leave = sdk_leave('10:41:00.000')
            append(self.sdk, leave[:-2])
            self.now += 0.5
            self.presence.poll_once()
            append(self.sdk, leave[-2:] + b'\n')
            append(self.fx.falcon, falcon_leave('10:41:00.300') + b'\n')
            self.now += 0.5
            self.presence.poll_once()
            self.sdk.write_bytes(sdk_join('10:50:00.000', sid=SID2) + b'\n')
            self.now += 0.5
            self.presence.poll_once()
            self.now += 0.5
            self.presence.poll_once()
            self.fx.falcon_lines([falcon_join('10:50:00.100'),
                                  falcon_success('10:50:00.200')], append=True)
            self.presence.poll_once()
            self.now += 3.0
            self.presence.poll_once()
        events = parse_events(captured.records, 2)
        self.assertEqual([event for event, _ in events],
                         ['review_started', 'changed', 'tail_suspect', 'tail_resolved',
                          'changed', 'tail_resolved', 'changed', 'changed', 'changed',
                          'review_started', 'changed'])
        changed = [fields for event, fields in events if event == 'changed']
        self.assertEqual([fields['state'] for fields in changed], [
            'joined/joined', 'unknown/log_gap', 'left/left', 'unknown/log_gap',
            'unknown/layer_mismatch', 'joined/joined'])
        self.assertEqual([fields['detail'] for fields in changed], [
            'None', 'rtc_suspect_tail', 'None', 'rtc_truncated', 'None', 'None'])
        self.assertEqual([fields['since_ms'] for fields in changed],
                         ['None', '500', '500', '500', '500', '3000'])
        self.assertEqual((changed[1]['prev'], changed[1]['rtc_tail']),
                         ('joined/joined', 'suspect'))
        self.assertEqual((changed[3]['rtc_cycles'], changed[3]['falcon']), ('1', 'left'))
        self.assertEqual((changed[4]['rtc_cycles'], changed[4]['falcon']), ('1', 'left'))
        reviews = [fields for event, fields in events if event.startswith('review')]
        self.assertEqual([fields['candidate'] for fields in reviews], ['joined', 'joined'])
        self.assertEqual(reviews[1]['rtc_cycles'], '1')
        seqs = [int(fields['seq']) for _, fields in events]
        self.assertEqual(seqs, sorted(seqs))
        self.assertEqual(len(set(seqs)), len(seqs))
        self.assert_sanitised(captured.records)

    def test_review_cancelled_marks_an_unpublished_candidate(self):
        self.fx.sdk('103000', [sdk_join('10:30:40.000')])
        self.fx.falcon_lines([falcon_join('10:30:40.100'),
                              falcon_success('10:30:40.200')])
        with self.assertLogs('gui.local_meeting', level='INFO') as captured:
            self.presence.poll_once()
            self.now += 1.0
            stat = sdk_stat('10:31:00.000')
            append(self.sdk, stat[:-1])
            self.presence.poll_once()
            append(self.sdk, stat[-1:] + b'\n')
            leave = sdk_leave('10:41:00.000')
            append(self.sdk, leave[:-2])
            self.now += 1.0
            self.presence.poll_once()
        events = parse_events(captured.records, 2)
        self.assertEqual([event for event, _ in events],
                         ['review_started', 'tail_suspect', 'tail_resolved',
                          'review_cancelled', 'changed'])
        self.assertEqual((events[3][1]['candidate'], events[3][1]['review_age_ms']),
                         ('joined', '2000'))
        self.assertEqual((events[4][1]['state'], events[4][1]['detail'],
                          events[4][1]['falcon_tail']),
                         ('unknown/log_gap', 'rtc_suspect_tail', 'None'))
        self.assertEqual(self.changes, [{
            'state': 'unknown', 'meeting_id': None, 'reason': 'log_gap',
            'detail': 'rtc_suspect_tail'}])

    def test_steady_joined_and_ordinary_tails_never_repeat_info_logs(self):
        with self.assertLogs('gui.local_meeting', level='INFO') as captured:
            self.joined()
        self.assertEqual(len(captured.records), 2)
        with self.assertNoLogs('gui.local_meeting', level='INFO'):
            stat = falcon_stat('10:31:00.000')
            append(self.fx.falcon, stat[:-3])
            for _ in range(10):
                self.now += 0.5
                self.presence.poll_once()
            append(self.fx.falcon, stat[-3:] + b'\n')
            line = sdk_stat('10:31:01.000')
            append(self.sdk, line[:-1])
            for _ in range(10):
                self.now += 0.5
                self.presence.poll_once()
        self.assertEqual(self.presence.snapshot(), JOINED)
        self.assertEqual(len(self.changes), 1)
        with self.assertLogs('gui.local_meeting', level='DEBUG') as debug:
            append(self.sdk, line[-1:] + b'\n')
            self.now += 0.5
            self.presence.poll_once()
            self.now += 0.5
            self.presence.poll_once()
        self.assertEqual([(event, fields['rtc_tail'], fields['falcon_tail'])
                          for event, fields in parse_events(debug.records, 2)],
                         [('tails', 'None', 'None')])

    def test_poll_failure_logs_exception_type_once_without_path(self):
        secret = str(self.fx.root / 'secret-user' / 'rtclog.log')

        class Failing:
            def refresh(self):
                raise PermissionError(13, 'Permission denied', secret)

        presence = LocalMeetingPresence(
            review_seconds=0, clock=lambda: self.now, poll_interval=0.01,
            watcher_factory=Failing)
        with self.assertLogs('gui.local_meeting', level='INFO') as captured:
            presence.start()
            deadline = time.monotonic() + 2.0
            while presence.snapshot()['reason'] != 'error' and time.monotonic() < deadline:
                time.sleep(0.01)
            time.sleep(0.1)
            presence.stop()
        messages = [record.getMessage() for record in captured.records]
        failures = [item for item in messages if 'poll failed' in item]
        self.assertEqual(len(failures), 1)
        self.assertIn('error=PermissionError', failures[0])
        self.assertIn('errno=13', failures[0])
        self.assertNotIn('secret-user', '\n'.join(messages))
        self.assertNotIn(self.temp.name, '\n'.join(messages))
        changed = [fields for event, fields in parse_events(captured.records, 2)
                   if event == 'changed']
        self.assertEqual([(fields['state'], fields['detail']) for fields in changed],
                         [('unknown/error', 'read_error')])
        self.assertEqual(presence.snapshot()['detail'], 'read_error')


if __name__ == '__main__':
    unittest.main()
