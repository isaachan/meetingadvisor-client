"""All runtime and build resources belong to the compatibility distribution."""
import os
from pathlib import Path
import sys

BUNDLE_ID = 'com.nioint.meetingadvisor.monterey'
APP_NAME = 'MeetingAdvisorMonterey'
REVISION = 1


def data_root() -> Path:
    override = os.environ.get('MEETINGADVISOR_MONTEREY_DATA_DIR')
    return Path(override).expanduser() if override else (
        Path.home() / 'Library/Application Support/gui-monterey')


def helper_path(name: str) -> Path:
    base = Path(sys._MEIPASS) if getattr(sys, 'frozen', False) else (  # type: ignore[attr-defined]
        Path(__file__).resolve().parents[2] / 'build/helpers')
    binary = base / name
    if not binary.is_file():
        raise RuntimeError(f'兼容版组件缺失：{name}，请重新安装 Monterey 软件包')
    return binary
