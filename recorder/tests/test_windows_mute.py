import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from recorder.audio.windows_mute import FeishuMuteDetector, button_state, detect_raw


class WindowsMuteTests(unittest.TestCase):
    def test_button_actions_are_inverted(self):
        self.assertIs(button_state('打开麦克风'), True)
        self.assertIs(button_state('关闭麦克风'), False)
        self.assertIsNone(button_state('麦克风'))

    def test_unknown_and_transition_fail_closed(self):
        now = [10.0]
        detector = FeishuMuteDetector(clock=lambda: now[0])
        detector.apply(False, 'toolbar', '', True)
        self.assertFalse(detector.get_state()['known'])
        detector.apply(False, 'toolbar', '', True)
        self.assertIs(detector.get_state()['muted'], False)
        detector.apply(True, 'toolbar', '', True)
        self.assertFalse(detector.get_state()['known'])
        detector.apply(True, 'toolbar', '', True)
        self.assertIs(detector.get_state()['muted'], True)
        detector.apply(None, 'unknown', '', True)
        self.assertFalse(detector.get_state()['known'])

    def test_source_change_keeps_confirmed_mute_value(self):
        now = [10.0]
        detector = FeishuMuteDetector(clock=lambda: now[0])
        detector.apply(False, 'floating_toolbar', '', True)
        detector.apply(False, 'floating_toolbar', '', True)
        self.assertIs(detector.get_state()['muted'], False)
        detector.apply(False, 'participant_view', '', True)
        self.assertTrue(detector.get_state()['known'])
        self.assertIs(detector.get_state()['muted'], False)
        detector.apply(True, 'participant_view', '', True)
        self.assertFalse(detector.get_state()['known'])

    def test_stalled_detector_is_unknown(self):
        now = [10.0]
        detector = FeishuMuteDetector(clock=lambda: now[0], stale_after=2)
        detector.apply(False, 'toolbar', '', True)
        detector.apply(False, 'toolbar', '', True)
        now[0] += 2.1
        self.assertFalse(detector.get_state()['known'])

    def test_detector_uses_feishu_toolbar_action(self):
        rect = SimpleNamespace(width=lambda: 600, height=lambda: 400)
        button = SimpleNamespace(ClassName='MiniDialogMicrophoneButton',
                                 Name='打开麦克风', GetChildren=Mock())
        window = SimpleNamespace(Name='飞书会议', BoundingRectangle=rect, ProcessId=123,
                                 GetChildren=lambda: [button])
        auto = SimpleNamespace(GetRootControl=lambda: SimpleNamespace(GetChildren=lambda: [window]))
        with patch('recorder.audio.windows_mute._process_name', return_value='feishu.exe'):
            result = detect_raw(auto, 'User')
        self.assertIs(result[0], True)
        self.assertEqual(result[1], 'floating_toolbar')
        self.assertEqual(result[2], 'icon=MiniDialogMicrophoneButton(打开麦克风)')
        self.assertIs(result[3], True)
        button.GetChildren.assert_not_called()

    def test_browser_meeting_window_is_not_treated_as_feishu(self):
        rect = SimpleNamespace(width=lambda: 600, height=lambda: 400)
        window = SimpleNamespace(Name='飞书会议 - Google Chrome', BoundingRectangle=rect,
                                 ProcessId=123, GetChildren=lambda: [])
        auto = SimpleNamespace(GetRootControl=lambda: SimpleNamespace(GetChildren=lambda: [window]))
        self.assertEqual(detect_raw(auto, 'User')[0], None)

    def _window(self, children, width=900, height=600):
        rect = SimpleNamespace(width=lambda: width, height=lambda: height)
        return SimpleNamespace(Name='飞书会议', BoundingRectangle=rect, ProcessId=123,
                               GetChildren=lambda: children)

    def _control(self, class_name='', name='', control_type='', children=None, **attrs):
        values = dict(ClassName=class_name, Name=name, ControlTypeName=control_type,
                      GetChildren=lambda: list(children or []), **attrs)
        return SimpleNamespace(**values)

    def _auto(self, window):
        return SimpleNamespace(GetRootControl=lambda: SimpleNamespace(GetChildren=lambda: [window]))

    def test_participant_row_detail_records_row_and_icon(self):
        rect = SimpleNamespace(width=lambda: 300, height=lambda: 40)
        button = self._control('ParticipantRowMicrophoneButton', '打开麦克风', 'Button')
        row = self._control('ParticipantRow', '王鹏伟', 'ListItemControl', [button],
                            BoundingRectangle=rect)
        window = self._window([row])
        with patch('recorder.audio.windows_mute._process_name', return_value='feishu.exe'):
            result = detect_raw(self._auto(window), '王鹏伟')
        self.assertEqual(result[:2], (True, 'participant_row'))
        self.assertIn('row=王鹏伟', result[2])
        self.assertIn('ParticipantRowMicrophoneButton(打开麦克风)', result[2])

    def test_global_participant_view_is_rejected_when_not_owned_by_self(self):
        icon = self._control('ParticipantViewMicrophoneButton', '关闭麦克风', 'Button')
        tile = self._control('ParticipantTile', '张三', 'Pane', [icon])
        window = self._window([tile])
        with patch('recorder.audio.windows_mute._process_name', return_value='feishu.exe'):
            result = detect_raw(self._auto(window), 'User')
        self.assertIsNone(result[0])
        self.assertEqual(result[1], 'unknown')
        self.assertIn('ParticipantViewMicrophoneButton(关闭麦克风)', result[2])
        self.assertIn('self_row=False', result[2])

    def test_participant_view_requires_self_owned_ancestor(self):
        icon = self._control('ParticipantViewMicrophoneButton', '关闭麦克风', 'Button')
        tile = self._control('ParticipantTile', 'User 的屏幕', 'Pane', [icon])
        window = self._window([tile])
        with patch('recorder.audio.windows_mute._process_name', return_value='feishu.exe'):
            result = detect_raw(self._auto(window), 'User')
        self.assertEqual(result[:2], (False, 'participant_view'))
        self.assertIn('owner=User 的屏幕', result[2])
        self.assertIn('ParticipantViewMicrophoneButton(关闭麦克风)', result[2])

    def test_small_window_arbitrary_button_is_not_treated_as_self(self):
        button = self._control('OtherButton', '打开麦克风', 'Button')
        window = self._window([button], width=300, height=200)
        with patch('recorder.audio.windows_mute._process_name', return_value='feishu.exe'):
            result = detect_raw(self._auto(window), 'User')
        self.assertIsNone(result[0])
        self.assertEqual(result[1], 'unknown')

    def test_unknown_detail_lists_observed_rows_for_debugging(self):
        button = self._control('ParticipantButton', '打开麦克风', 'Button')
        row = self._control('ParticipantRow', '张三', 'ListItemControl', [button])
        window = self._window([row])
        with patch('recorder.audio.windows_mute._process_name', return_value='feishu.exe'):
            result = detect_raw(self._auto(window), 'User')
        self.assertEqual(result[1], 'unknown')
        self.assertIn("self='User'", result[2])
        self.assertIn('rows=张三', result[2])


if __name__ == '__main__':
    unittest.main()
