"""Device-local configuration: server_url + device_token.

The device_token is a *device credential* (CONTRACT_ADVISOR_API §8), not a
user OAuth token; the red line "user credentials never leave the cloud" is
unchanged. macOS uses private local JSON files so app updates never require
Keychain authorization. Other platforms retain the keyring-backed store.
"""

import ipaddress
import json
import logging
import os
import sys
import tempfile
import threading
from pathlib import Path
from urllib import parse

LOG = logging.getLogger(__name__)

SERVICE = 'gui'
LEGACY_SERVICE = 'macos-gui'  # 2026-11-23 模块更名前的服务名；仅用于一次性迁移读取
KEY_SERVER_URL = 'server_url'
KEY_DEVICE_TOKEN = 'device_token'
KEY_AUTO_CONNECT = 'auto_connect'
KEY_STOPPED_SESSION = 'stopped_session'
KEY_AUTO_START = 'auto_start'
KEY_TRAY_HINT_SHOWN = 'tray_hint_shown'
KEY_LEGACY_MIGRATED = 'legacy_migrated'
KEY_DEFERRED_VERSION = 'deferred_update_version'
KEY_DIAGNOSTICS_ENABLED = 'diagnostics_enabled'
KEY_NOTIFICATION_CURSOR = 'notification_cursor'
KEY_NOTIFICATION_PAUSED = 'notification_paused'

# 首开免配置：未显式保存过地址时使用的默认会参谋服务器（docs/DEPLOYMENT.md）。
DEFAULT_SERVER_URL = 'http://meetingadvisor-admin.nioint.com'
# 开发者测试口子：设置后覆盖默认/已保存的服务器地址，不落盘。
SERVER_URL_ENV = 'GUI_SERVER_URL'
DEFAULT_AUTO_CONNECT = True
DEFAULT_AUTO_START = True

# 历史默认地址（域名拆分前）。命中的存量配置自动升级，避免客户端一直连旧域名。
OBSOLETE_DEFAULT_SERVER_URLS = ('http://meeting-advisor.nioint.com',)


class MemoryConfigStore:
    """In-memory store (tests and keyring-less environments)."""

    def __init__(self):
        self.values = {}

    def get(self, key):
        return self.values.get(key)

    def set(self, key, value):
        self.values[key] = value

    def delete(self, key):
        self.values.pop(key, None)


class FileConfigStore:
    """Cached local settings and device credentials, with private atomic writes.

    This deliberately never imports keyring or migrates its old entries. The
    first launch after switching storage requires a fresh browser login.
    """

    def __init__(self, root: Path):
        self.root = Path(root)
        if self.root.is_symlink():
            raise OSError('配置目录不能是符号链接')
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.root.chmod(0o700)
        self._config_path = self.root / 'config.json'
        self._credentials_path = self.root / 'credentials.json'
        self._lock = threading.Lock()
        self._values = {
            self._config_path: self._read(self._config_path),
            self._credentials_path: self._read(self._credentials_path),
        }

    def _read(self, path: Path) -> dict[str, str]:
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            return {}
        with os.fdopen(fd, 'r', encoding='utf-8') as handle:
            os.fchmod(handle.fileno(), 0o600)
            try:
                values = json.load(handle)
            except (ValueError, UnicodeDecodeError):
                LOG.warning('invalid configuration file: %s', path.name)
                return {}
        if not isinstance(values, dict):
            LOG.warning('invalid configuration file: %s', path.name)
            return {}
        return {key: value for key, value in values.items()
                if isinstance(key, str) and isinstance(value, str)
                and self._path_for(key) == path}

    def _path_for(self, key):
        return self._credentials_path if key == KEY_DEVICE_TOKEN else self._config_path

    def _write(self, path, values):
        fd, name = tempfile.mkstemp(prefix=f'.{path.name}.', dir=self.root)
        temporary = Path(name)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                json.dump(values, handle, ensure_ascii=False, indent=2)
                handle.write('\n')
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

    def get(self, key):
        with self._lock:
            return self._values[self._path_for(key)].get(key)

    def set(self, key, value):
        if not isinstance(key, str) or not isinstance(value, str):
            raise ValueError('configuration keys and values must be strings')
        with self._lock:
            path = self._path_for(key)
            values = dict(self._values[path])
            values[key] = value
            self._write(path, values)
            self._values[path] = values

    def delete(self, key):
        with self._lock:
            path = self._path_for(key)
            if key not in self._values[path]:
                return
            values = dict(self._values[path])
            del values[key]
            self._write(path, values)
            self._values[path] = values


class KeyringConfigStore:
    """OS keychain-backed store; falls back to memory when no backend exists."""

    # keyring operation -> MemoryConfigStore method (APIs differ).
    _FALLBACK_OPS = {'get_password': 'get', 'set_password': 'set',
                     'delete_password': 'delete'}

    def __init__(self):
        self._fallback = MemoryConfigStore()
        self._use_keyring = True

    def _call(self, operation, key, *args):
        if not self._use_keyring:
            return getattr(self._fallback, self._FALLBACK_OPS[operation])(key, *args)
        import keyring
        try:
            return getattr(keyring, operation)(SERVICE, key, *args)
        except Exception:
            self._use_keyring = False
            return getattr(self._fallback, self._FALLBACK_OPS[operation])(key, *args)

    def get(self, key):
        return self._call('get_password', key)

    def set(self, key, value):
        self._call('set_password', key, value)

    def delete(self, key):
        self._call('delete_password', key)


def default_store():
    if sys.platform == 'darwin':
        store = FileConfigStore(Path.home() / 'Library' / 'Application Support' / 'gui')
    else:
        store = KeyringConfigStore()
        migrate_legacy_service(store)
    upgrade_obsolete_default_url(store)
    upgrade_local_dev_server_url(store)
    return store


def migrate_legacy_service(store):
    """把旧服务名（macos-gui）下保存的配置一次性拷贝到新服务名（gui）。

    迁移只执行一次（以 KEY_LEGACY_MIGRATED 标记）。否则用户退出登录或
    更改服务器后清掉的 device_token 会在下次启动时被旧条目重新导入，
    看起来就像设置从未生效。

    Best-effort：任何失败（无 keyring 后端、Keychain ACL 拒绝）都只是
    保持新服务名为空——用户回到首次使用流程重新填写，行为不变。
    """
    if not isinstance(store, KeyringConfigStore):
        return
    try:
        import keyring
        if keyring.get_password(SERVICE, KEY_LEGACY_MIGRATED) == 'true':
            return
        for key in (KEY_SERVER_URL, KEY_DEVICE_TOKEN, KEY_AUTO_CONNECT):
            if keyring.get_password(SERVICE, key) is not None:
                continue
            value = keyring.get_password(LEGACY_SERVICE, key)
            if value is not None:
                keyring.set_password(SERVICE, key, value)
        keyring.set_password(SERVICE, KEY_LEGACY_MIGRATED, 'true')
    except Exception:
        pass


def upgrade_obsolete_default_url(store):
    """把历史上的默认服务器地址升级到当前默认地址。

    客户端曾默认连接 `http://meeting-advisor.nioint.com`；域名拆分后该地址
    已废弃。命中的存量配置连同其设备凭据一起清掉，引导用户在新地址重新登录。
    """
    if store.get(KEY_SERVER_URL) in OBSOLETE_DEFAULT_SERVER_URLS:
        store.set(KEY_SERVER_URL, DEFAULT_SERVER_URL)
        store.delete(KEY_DEVICE_TOKEN)


def _is_loopback_server_url(url):
    if not isinstance(url, str) or not url.strip():
        return False
    try:
        host = (parse.urlsplit(url.strip()).hostname or '').lower()
    except ValueError:
        return False
    if not host:
        return False
    if host == 'localhost' or host.endswith('.localhost'):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_loopback or address.is_unspecified


def upgrade_local_dev_server_url(store):
    """把历史遗留的本机开发地址迁回默认服务器。

    旧版设置页允许保存本机联调地址（如 ``http://127.0.0.1:8380``），0.1.19
    起设置页不再提供修改入口。若继续沿用该地址，用户停掉本机服务后将永远
    拿不到登录链接，并会连到本机开发认证应用。本地联调应改用
    ``GUI_SERVER_URL`` 环境变量，不落盘。
    """
    url = store.get(KEY_SERVER_URL)
    if _is_loopback_server_url(url):
        LOG.info('resetting legacy local server url to default')
        store.set(KEY_SERVER_URL, DEFAULT_SERVER_URL)
        store.delete(KEY_DEVICE_TOKEN)


def normalize_server_url(url):
    """Strip trailing slashes; keep scheme+host as the API base URL."""
    if not isinstance(url, str):
        raise ValueError('server url must be a string')
    value = url.strip().rstrip('/')
    if not value.startswith(('http://', 'https://')):
        raise ValueError('server url must start with http:// or https://')
    if len(value) > 512:
        raise ValueError('server url too long')
    return value


def server_url(store):
    """Effective server base URL, with the developer env override."""
    override = os.environ.get(SERVER_URL_ENV, '').strip()
    if override:
        try:
            return normalize_server_url(override)
        except ValueError:
            LOG.warning('ignoring invalid %s: %r', SERVER_URL_ENV, override)
    return store.get(KEY_SERVER_URL) or DEFAULT_SERVER_URL


def load_state(store):
    return {'server_url': store.get(KEY_SERVER_URL) or None,
            'device_token': store.get(KEY_DEVICE_TOKEN) or None,
            'auto_connect': auto_connect_enabled(store)}


def auto_connect_enabled(store):
    value = store.get(KEY_AUTO_CONNECT)
    return DEFAULT_AUTO_CONNECT if value is None else value == 'true'


def save_auto_connect(store, enabled):
    store.set(KEY_AUTO_CONNECT, 'true' if enabled else 'false')


def auto_start_enabled(store):
    value = store.get(KEY_AUTO_START)
    return DEFAULT_AUTO_START if value is None else value == 'true'


def save_auto_start(store, enabled):
    store.set(KEY_AUTO_START, 'true' if enabled else 'false')


def tray_hint_shown(store):
    return store.get(KEY_TRAY_HINT_SHOWN) == 'true'


def mark_tray_hint_shown(store):
    store.set(KEY_TRAY_HINT_SHOWN, 'true')


def save_server_url(store, url):
    value = normalize_server_url(url)
    store.set(KEY_SERVER_URL, value)
    return value


def save_device_token(store, token):
    if not isinstance(token, str) or not token:
        raise ValueError('device token required')
    store.set(KEY_DEVICE_TOKEN, token)


def clear_device_token(store):
    store.delete(KEY_DEVICE_TOKEN)


def diagnostics_enabled(store):
    return store.get(KEY_DIAGNOSTICS_ENABLED) == 'true'


def save_diagnostics_enabled(store, enabled):
    store.set(KEY_DIAGNOSTICS_ENABLED, 'true' if enabled else 'false')


def deferred_version(store):
    """Version the user asked to be reminded about on the next launch."""
    return store.get(KEY_DEFERRED_VERSION) or None


def save_deferred_version(store, version):
    if not isinstance(version, str) or not version:
        raise ValueError('version required')
    store.set(KEY_DEFERRED_VERSION, version)


def clear_deferred_version(store):
    store.delete(KEY_DEFERRED_VERSION)


def notification_paused(store):
    """Whether desktop popups are paused locally (default: not paused)."""
    return store.get(KEY_NOTIFICATION_PAUSED) == 'true'


def save_notification_paused(store, paused):
    store.set(KEY_NOTIFICATION_PAUSED, 'true' if paused else 'false')


def notification_cursor(store):
    return store.get(KEY_NOTIFICATION_CURSOR) or None


def save_notification_cursor(store, cursor):
    if not isinstance(cursor, str) or not cursor:
        raise ValueError('notification cursor required')
    store.set(KEY_NOTIFICATION_CURSOR, cursor)


def clear_notification_cursor(store):
    store.delete(KEY_NOTIFICATION_CURSOR)
