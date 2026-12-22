"""Optional process-local passive diagnostics sink.

Recorder modules call :func:`emit` at lifecycle and audio-chain checkpoints.
By default there is no sink and every call is a cheap no-op, preserving CLI
and test behavior. The GUI installs a sink while diagnostic mode is active.
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
import threading
import time

Sink = Callable[[dict], None]

_lock = threading.Lock()
_sink: Sink | None = None


def set_sink(sink: Sink | None) -> None:
    global _sink
    with _lock:
        _sink = sink


def is_enabled() -> bool:
    return _sink is not None


def emit(category: str, name: str, /, **fields) -> None:
    sink = _sink
    if sink is None:
        return
    record = dict(fields)
    record.update({
        'wall': datetime.now(timezone.utc).isoformat(timespec='milliseconds'),
        'mono': round(time.monotonic(), 3),
        'category': category,
        'event': name,
    })
    try:
        sink(record)
    except Exception:  # noqa: BLE001 - diagnostics must never break capture
        pass
