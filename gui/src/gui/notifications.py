"""Desktop notification state: event normalization and dedupe.

The server renders the final plain text; the client only keeps the last seen
ids locally to avoid duplicate popups after a restart or an interrupted cursor
write. No notification history is stored locally.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any

LOG = logging.getLogger(__name__)

SEEN_LIMIT = 200
DEFAULT_PAGE_LIMIT = 50
MAX_TEXT_LENGTH = 4000
TOAST_DURATION_MS = 9000
CARD_MAX_HEIGHT = 360
MAX_PAGES_PER_POLL = 20

STATE_FILENAME = 'notifications.json'


def normalize_notification(raw: Any) -> dict[str, Any] | None:
    """Validate one server event; None when it cannot be identified."""
    if not isinstance(raw, dict):
        return None
    event_id = raw.get('id')
    if not isinstance(event_id, str) or not event_id:
        return None

    def optional_str(key: str) -> str | None:
        value = raw.get(key)
        return value if isinstance(value, str) and value else None

    text = raw.get('text')
    if not isinstance(text, str):
        text = ''
    if len(text) > MAX_TEXT_LENGTH:
        text = text[:MAX_TEXT_LENGTH].rstrip() + '…'
    created = raw.get('created_at')
    created_at = (float(created)
                  if isinstance(created, (int, float))
                  and not isinstance(created, bool) else 0.0)
    cursor = optional_str('cursor')
    return {
        'id': event_id,
        'kind': optional_str('kind') or '',
        'category': optional_str('category') or '',
        'title': optional_str('title'),
        'meeting_no': optional_str('meeting_no'),
        'session_id': optional_str('session_id'),
        'text': text,
        'created_at': created_at,
        'popup': bool(raw.get('popup')),
        'cursor': cursor,
    }


def notification_heading(event: dict[str, Any]) -> str:
    """Title line fallback: title -> meeting_no -> empty (hide the row)."""
    for key in ('title', 'meeting_no'):
        value = event.get(key)
        if isinstance(value, str) and value:
            return value
    return ''


class NotificationStore:
    """Seen notification ids, optionally persisted as JSON for dedupe."""

    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path is not None else None
        self._seen: list[str] = []
        self._load()

    def _load(self) -> None:
        if self.path is None:
            return
        try:
            with self.path.open('r', encoding='utf-8') as handle:
                payload = json.load(handle)
        except FileNotFoundError:
            return
        except (OSError, ValueError, UnicodeDecodeError):
            LOG.warning('invalid notification state file: %s', self.path.name)
            return
        if not isinstance(payload, dict):
            return
        seen = payload.get('seen')
        if isinstance(seen, list):
            for item in seen:
                if isinstance(item, str) and item and item not in self._seen:
                    self._seen.append(item)
            self._seen = self._seen[-SEEN_LIMIT:]
        if 'history' in payload:
            self.persist()

    def is_seen(self, event_id: str) -> bool:
        return event_id in self._seen

    def add(self, event: dict[str, Any]) -> bool:
        """Record an event id; False when its id was already processed."""
        event_id = event.get('id')
        if not isinstance(event_id, str) or not event_id:
            return False
        if event_id in self._seen:
            return False
        self._seen.append(event_id)
        if len(self._seen) > SEEN_LIMIT:
            self._seen = self._seen[-SEEN_LIMIT:]
        return True

    def clear(self) -> None:
        self._seen = []
        self.persist()

    def persist(self) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd, name = tempfile.mkstemp(prefix=f'.{self.path.name}.',
                                        dir=self.path.parent)
            temporary = Path(name)
            try:
                with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                    fchmod = getattr(os, 'fchmod', None)
                    if fchmod is not None:
                        try:
                            fchmod(handle.fileno(), 0o600)
                        except OSError:
                            pass
                    json.dump({'seen': self._seen},
                              handle, ensure_ascii=False, indent=2)
                    handle.write('\n')
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, self.path)
            finally:
                temporary.unlink(missing_ok=True)
        except OSError:
            LOG.warning('cannot persist notification state', exc_info=True)
