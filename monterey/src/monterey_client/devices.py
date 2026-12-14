"""Fresh Core Audio inventory and explicit, fail-closed audio routing checks."""
from dataclasses import dataclass
import json
import subprocess

from .paths import helper_path
from .permissions import MicrophonePermission

VIRTUAL_UID = 'monterey_virtual_uid'
OUTPUT_UID = 'monterey_output_uid'
CONFIRMED = 'monterey_route_confirmed'


class PreparationError(RuntimeError):
    """A local setup issue, safe to display without exposing protocol details."""


class NativeInventory:
    def __init__(self, *, microphone=None):
        self.microphone = microphone or MicrophonePermission()

    def __call__(self, *, request_permissions=False):
        args = [str(helper_path('monterey_devices'))]
        if request_permissions:
            args.append('--request-permissions')
        try:
            result = subprocess.run(args, capture_output=True, text=True,
                                    check=True, timeout=10 if request_permissions else 3)
            value = json.loads(result.stdout)
            if not isinstance(value, dict) or not isinstance(value.get('devices'), list):
                raise ValueError('invalid device inventory')
            value.setdefault('permissions', {})['microphone'] = self.microphone.status()
            return value
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            raise PreparationError('无法检查音频设备，请重新打开兼容版后重试') from exc


@dataclass(frozen=True)
class Route:
    virtual: dict
    output: dict
    microphone: dict


def is_virtual(device):
    return ('blackhole' in (device.get('name', '') + device.get('uid', '')).casefold()
            and device.get('inputs', 0) > 0 and device.get('outputs', 0) > 0)


def selection(store):
    return {VIRTUAL_UID: store.get(VIRTUAL_UID), OUTPUT_UID: store.get(OUTPUT_UID),
            CONFIRMED: store.get(CONFIRMED)}


def validate_route(snapshot, settings, *, permissions=True) -> Route:
    devices = {d['uid']: d for d in snapshot['devices'] if d.get('uid') and d.get('alive')}
    virtual = devices.get(settings.get(VIRTUAL_UID))
    output = devices.get(settings.get(OUTPUT_UID))
    if virtual is None or not is_virtual(virtual):
        raise PreparationError('请安装 BlackHole 2ch，并在「采集准备」中选择虚拟音频设备')
    if output is None or virtual['uid'] not in output.get('subdevices', []):
        raise PreparationError('请选择同时包含 BlackHole 和扬声器／耳机的多输出设备')
    physical = [devices[uid] for uid in output.get('subdevices', [])
                if uid in devices and uid != virtual['uid'] and devices[uid].get('outputs', 0) > 0
                and not is_virtual(devices[uid])]
    if not physical or output.get('outputs', 0) < 1:
        raise PreparationError('多输出设备的扬声器／耳机不可用，请检查音频 MIDI 设置')
    for key in ('default_output', 'system_output'):
        default = devices.get(snapshot.get(key), {})
        if default.get('uid') == virtual['uid'] or virtual['uid'] in default.get('subdevices', []):
            raise PreparationError('请将系统默认输出恢复为扬声器／耳机，仅在飞书内选择多输出设备')
    mic = devices.get(snapshot.get('default_input'), {})
    if (mic.get('inputs', 0) < 1 or is_virtual(mic)
            or virtual['uid'] in mic.get('subdevices', [])):
        raise PreparationError('请将系统默认输入设为真实麦克风，避免将远端声音重复上传')
    if settings.get(CONFIRMED) != 'true':
        raise PreparationError('请在飞书中选择对应扬声器后，在「采集准备」确认音频路由')
    if permissions:
        granted = snapshot.get('permissions', {})
        if not granted.get('screen') or not granted.get('accessibility'):
            raise PreparationError('请为兼容版授权「屏幕录制」和「辅助功能」，然后重新检测')
        if granted.get('microphone') != 'granted':
            raise PreparationError('麦克风尚未授权，请在「采集准备」点击「请求授权」；已拒绝时请到麦克风隐私设置中允许本 App')
    return Route(virtual, output, mic)
