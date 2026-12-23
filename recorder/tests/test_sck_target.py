import subprocess
import sys
import unittest

from recorder.audio.sck_capture import ensure_helper_binary


@unittest.skipUnless(sys.platform == 'darwin', 'Swift helper requires macOS')
class SCKTargetMatchTests(unittest.TestCase):
    def test_excludes_apple_system_xpc_and_keeps_feishu_apps(self):
        binary = ensure_helper_binary()
        hints = 'com.electron.lark,lark,feishu,飞书'
        cases = [
            ('com.apple.appkit.xpc.ThemeWidgetControlViewService',
             'ThemeWidgetControlViewService (飞书会议)', 'false'),
            ('com.apple.appkit.xpc.ThemeWidgetControlViewService',
             'ThemeWidgetControlViewService (飞书)', 'false'),
            ('com.electron.lark.iron', '飞书会议', 'true'),
            ('com.electron.lark', '飞书', 'true'),
        ]
        for bundle_id, name, expected in cases:
            with self.subTest(bundle_id=bundle_id, name=name):
                output = subprocess.check_output(
                    [str(binary), '--check-match', bundle_id, name, hints],
                    text=True)
                self.assertEqual(output.strip(), expected)


if __name__ == '__main__':
    unittest.main()
