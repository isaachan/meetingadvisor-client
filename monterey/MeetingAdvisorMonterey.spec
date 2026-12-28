# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
import json
import tomllib

COMPAT = Path(SPECPATH)
ROOT = COMPAT.parent
BUILD = COMPAT / 'build'
VERSION = tomllib.loads((ROOT / 'gui/pyproject.toml').read_text())['project']['version']
METADATA = f'gui-{VERSION}.dist-info'
REVISION = json.loads((BUILD / 'build-info.json').read_text())['revision']

a = Analysis(
    [str(COMPAT / 'launcher.py')],
    pathex=[str(COMPAT / 'src'), str(ROOT / 'gui/src'), str(ROOT / 'recorder/src'),
            str(BUILD / 'metadata')],
    binaries=[(str(BUILD / 'helpers/monterey_mute'), '.'),
              (str(BUILD / 'helpers/monterey_devices'), '.'),
              (str(BUILD / 'helpers/libmonterey_permissions.dylib'), '.')],
    datas=[(str(ROOT / 'assets/icon.png'), 'assets'),
           (str(BUILD / 'metadata' / METADATA), METADATA),
           (str(BUILD / 'build-info.json'), '.'),
           (str(BUILD / 'licenses'), 'licenses'),
           (str(COMPAT / 'README.md'), '.')],
    hiddenimports=['_sounddevice_data', 'soxr', 'numpy', 'truststore', 'certifi',
                   'websockets.asyncio.client'],
    excludes=['keyring', 'tkinter', 'PySide6.QtQml', 'PySide6.QtQuick',
              'recorder.audio.sck_capture', 'recorder.audio.windows_loopback'],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='MeetingAdvisorMonterey',
          debug=False, strip=False, upx=False, console=False, argv_emulation=False,
          target_arch='arm64', icon=str(BUILD / 'MeetingAdvisorMonterey.icns'))
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='MeetingAdvisorMonterey')
app = BUNDLE(coll, name='MeetingAdvisorMonterey.app',
             icon=str(BUILD / 'MeetingAdvisorMonterey.icns'),
             bundle_identifier='com.nioint.meetingadvisor.monterey', version=VERSION,
             info_plist={
                 'CFBundleDisplayName': '会参谋 · Monterey',
                 'LSUIElement': True,
                 'CFBundleShortVersionString': VERSION,
                 'CFBundleVersion': VERSION,
                 'LSMinimumSystemVersion': '12.3',
                 'NSHighResolutionCapable': True,
                 'NSMicrophoneUsageDescription': '采集会议发言，仅在飞书确认未静音且音频路由正常时打开麦克风',
                 'NSScreenCaptureUsageDescription': '识别飞书会议麦克风图标，跟随会议静音状态',
                 'MeetingAdvisorMontereyRevision': str(REVISION),
             })
