"""Platform policy: capture sources, retention roots and minimization.

Platform modules must keep recorder imports inside their functions: CI
imports this package on Linux, where the Windows/macOS backends are absent.
"""
import sys
from pathlib import Path


def _impl():
    if sys.platform == 'win32':
        from . import windows
        return windows
    if sys.platform == 'darwin':
        from . import macos
        return macos
    from . import generic
    return generic


def create_sources(mic_enabled: bool) -> list:
    return _impl().create_sources(mic_enabled)


def capture_root() -> Path:
    return _impl().capture_root()


def log_root() -> Path:
    return _impl().log_root()


def diagnostics_root() -> Path:
    """Private local folder for passive diagnostic sessions."""
    return _impl().diagnostics_root()


def notification_root() -> Path:
    """Local folder for the desktop notification dedupe state file."""
    return _impl().notification_root()


def presence_log_root():
    """Directory containing ByteView native RTC/FALCON logs, if known."""
    return _impl().presence_log_root()


def update_root() -> Path:
    """Where downloaded update archives are staged (not the install dir)."""
    return _impl().update_root()


def installer():
    """Platform update handoff implementation (prepare/commit)."""
    return _impl().installer()


def minimize_to_tray() -> bool:
    """macOS uses native Dock minimization; other platforms prefer the tray."""
    return _impl().minimize_to_tray()


def configure_notification_window(widget, *, reapply: bool = False) -> bool:
    """Apply native desktop-popup window attributes (macOS only)."""
    return _impl().configure_notification_window(widget, reapply=reapply)


def configure_accessory_application() -> bool:
    """Hide the Dock icon and keep the app in the tray/menu bar (macOS only)."""
    return _impl().configure_accessory_application()


def hide_from_taskbar(widget) -> bool:
    """Keep a top-level window out of the taskbar and Alt+Tab (Windows only)."""
    return _impl().hide_from_taskbar(widget)


def restore_taskbar_presence(widget) -> bool:
    """Restore a taskbar button when the tray is unavailable (Windows only)."""
    return _impl().restore_taskbar_presence(widget)


def activate_application() -> None:
    """Bring the app to the foreground after a user popup click (macOS only)."""
    _impl().activate_application()
