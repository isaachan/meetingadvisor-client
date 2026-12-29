"""ByteView log parsing, startup replay and local presence review."""
import os
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from gui.local_meeting import ByteViewLogWatcher, LocalMeetingPresence

DAY = date(2026, 12, 28)
ROOM = '7723756209014131695'
ROOM2 = '7723756209014131696'
UID = '12345'
SID1 = 'a' * 32
SID2 = 'b' * 32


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


class WatcherTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.fx = LogFixture(self.temp.name)

    def watcher(self):
        return ByteViewLogWatcher(self.fx.root, day_provider=lambda: DAY)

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
        self.assertEqual(state, {'state': 'joined', 'meeting_id': ROOM,
                                 'reason': 'joined'})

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
        state = watcher.refresh()
        self.assertEqual(state, {'state': 'joined', 'meeting_id': ROOM,
                                 'reason': 'joined'})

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


if __name__ == '__main__':
    unittest.main()
