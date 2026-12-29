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


from .local_meeting import LocalMeetingPresence  # noqa: E402,F401
