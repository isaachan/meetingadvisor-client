"""Local meeting evidence and bounded reconnect policy for automatic sessions."""
import logging
import sys
import time

LOG = logging.getLogger(__name__)


class AutoReconnect:
    def __init__(self, *, clock=time.monotonic):
        self.clock = clock
        self.session_id = None
        self.next_at = 0
        self.failures = 0

    def ready(self, session_id):
        if session_id != self.session_id:
            self.session_id, self.next_at, self.failures = session_id, 0, 0
        return self.clock() >= self.next_at

    def attempted(self):
        self.next_at = self.clock() + min(60, 2 ** min(self.failures + 1, 6))
        self.failures += 1

    def connected(self):
        self.failures = 0


def default_detector():
    if sys.platform == 'darwin':
        from recorder.audio.macos_mute import MacFeishuMuteDetector
        return MacFeishuMuteDetector()
    if sys.platform == 'win32':
        from recorder.audio.windows_mute import FeishuMuteDetector
        return FeishuMuteDetector()
    return None


class LocalMeetingPresence:
    def __init__(self, *, detector_factory=default_detector):
        self.detector_factory = detector_factory
        self.detector = None

    def __call__(self):
        try:
            if self.detector is None:
                self.detector = self.detector_factory()
                if self.detector is None:
                    return False
                self.detector.start()
            state = self.detector.get_state()
            return state.get('in_meeting') is True and state.get('source') not in (
                'none', 'stopped', 'stale', 'error')
        except Exception:
            LOG.exception('local Feishu presence unavailable')
            return False

    def stop(self):
        if self.detector is not None:
            self.detector.stop()
            self.detector = None
