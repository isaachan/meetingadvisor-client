"""Client update logic: decision, state machine, and background worker.

The decision function is pure and headless. :class:`Updater` owns the
dedicated worker thread; it never touches Controller state directly and only
reports through Qt signals (delivered to the UI thread by Qt's queued
connection).
"""

import logging
import platform
import sys
import threading
import time

from PySide6.QtCore import QObject, Signal

from . import config as config_mod
from . import platforms
from .update_client import (
    UpdateError,
    asset_for,
    download as download_asset,
    fetch_manifest as fetch_manifest_default,
)
from .version import compare, is_newer, parse

LOG = logging.getLogger(__name__)

KIND_NONE = 'none'
KIND_RECOMMENDED = 'recommended'
KIND_FORCED = 'forced'


def _format(parts):
    return '.'.join(str(part) for part in parts)


def decide(manifest, current_version, *, server_min_supported=None,
           platform_name=None, machine=None):
    """Choose the update action for ``current_version``.

    The server's 426 ``min_supported`` is the only forced-upgrade source; the
    manifest only drives recommended upgrades via its ``version``. Unparseable
    versions compare as "no update", and the manifest asset is only offered
    when it is new enough for the requirement.
    """
    current = parse(current_version)
    if current is None:
        return {'kind': KIND_NONE}
    manifest = manifest if isinstance(manifest, dict) else {}
    manifest_version = manifest.get('version')

    required = parse(server_min_supported)
    if required is not None and required > current:
        asset = asset_for(manifest, platform_name=platform_name, machine=machine)
        target = manifest_version
        if parse(manifest_version) is None or compare(manifest_version, _format(required)) == -1:
            target, asset = _format(required), None
        return {'kind': KIND_FORCED, 'version': target,
                'min_supported': _format(required), 'asset': asset,
                'notes_url': manifest.get('notes_url')}

    if is_newer(manifest_version, current_version):
        return {'kind': KIND_RECOMMENDED, 'version': manifest_version,
                'min_supported': None,
                'asset': asset_for(manifest, platform_name=platform_name,
                                   machine=machine),
                'notes_url': manifest.get('notes_url')}
    return {'kind': KIND_NONE}


class Updater(QObject):
    """Runs manifest fetch, download and prepare() off the UI thread."""

    available = Signal(dict)          # decision (recommended | forced)
    progress = Signal(int, int)       # bytes received, total
    ready = Signal(dict)              # {'decision': ..., 'archive': ...}
    failed = Signal(dict)             # {'stage': ..., 'error': ...}
    state_changed = Signal(str)       # idle|available|downloading|ready|failed

    def __init__(self, store, current_version, *, installer=None,
                 fetch_manifest=None, download=None, update_root=None,
                 parent=None):
        super().__init__(parent)
        self.store = store
        self.current_version = current_version
        self.state = 'idle'
        self._installer = installer
        self._fetch_manifest = fetch_manifest or fetch_manifest_default
        self._download = download or download_asset
        self._update_root = update_root or platforms.update_root
        self._manifest = None
        self._server_min_supported = None
        self._busy = False
        self._lock = threading.Lock()
        self._thread = None
        self._stage = None

    # -- synchronous core (tests call these directly) -------------------------

    def check_now(self, *, opener=None):
        started = time.monotonic()
        LOG.info('update check started current=%s platform=%s machine=%s min_supported=%s',
                 self.current_version, sys.platform, platform.machine(),
                 self._server_min_supported)
        manifest = self._fetch_manifest(opener=opener)
        self._manifest = manifest
        decision = self._decide(manifest)
        asset = decision.get('asset')
        LOG.info('update check completed current=%s latest=%s kind=%s asset=%s elapsed=%.3fs',
                 self.current_version, manifest.get('version'), decision['kind'],
                 asset.get('name') if isinstance(asset, dict) else None,
                 time.monotonic() - started)
        return decision

    def _decide(self, manifest):
        return decide(manifest, self.current_version,
                      server_min_supported=self._server_min_supported)

    def note_server_min_supported(self, value):
        """Remember a 426 min_supported; returns the resulting decision."""
        self._server_min_supported = value
        return self._decide(self._manifest)

    def download_now(self, decision, *, opener=None):
        self._stage = 'download'
        started = time.monotonic()
        asset = decision.get('asset')
        LOG.info('update download started current=%s target=%s asset=%s',
                 self.current_version, decision.get('version'), (asset or {}).get('name'))
        if not asset:
            raise UpdateError('没有适用于本机的更新包')
        archive = self._download(
            asset, self._update_root(), opener=opener,
            progress=lambda received, total: self.progress.emit(received, total))
        self._stage = 'prepare'
        LOG.info('update prepare started archive=%s download_elapsed=%.3fs',
                 archive, time.monotonic() - started)
        self._installer_or_default().prepare(archive)
        LOG.info('update prepare completed target=%s archive=%s total_elapsed=%.3fs',
                 decision.get('version'), archive, time.monotonic() - started)
        return {'decision': decision, 'archive': str(archive)}

    def commit(self):
        started = time.monotonic()
        LOG.info('update commit started current=%s', self.current_version)
        try:
            outcome = self._installer_or_default().commit()
        except Exception:
            LOG.exception('update commit failed elapsed=%.3fs', time.monotonic() - started)
            raise
        LOG.info('update commit completed outcome=%s elapsed=%.3fs',
                 outcome, time.monotonic() - started)
        return outcome

    # -- background wrappers (results via queued signals) ---------------------

    def start_check(self):
        return self._spawn(self._run_check)

    def start_download(self, decision):
        return self._spawn(lambda: self._run_download(decision))

    def _spawn(self, work):
        with self._lock:
            if self._busy:
                LOG.info('update worker request skipped busy=True state=%s', self.state)
                return False
            self._busy = True
        self._thread = threading.Thread(target=self._run, args=(work,), daemon=True)
        self._thread.start()
        return True

    def _run(self, work):
        try:
            work()
        except Exception:  # noqa: BLE001 - worker thread must not crash the app
            LOG.exception('update worker failed')
        finally:
            with self._lock:
                self._busy = False

    def _run_check(self):
        self._stage = 'check'
        started = time.monotonic()
        try:
            decision = self.check_now()
        except Exception as exc:
            LOG.exception('update check failed current=%s elapsed=%.3fs',
                          self.current_version, time.monotonic() - started)
            self._set_state('failed')
            self.failed.emit({'stage': 'check', 'error': str(exc)})
            return
        if decision['kind'] == KIND_NONE:
            self._set_state('idle')
            return
        self._set_state('available')
        self.available.emit(decision)

    def _run_download(self, decision):
        self._stage = 'download'
        started = time.monotonic()
        self._set_state('downloading')
        try:
            result = self.download_now(decision)
        except Exception as exc:  # noqa: BLE001 - report download/prepare failure
            LOG.exception('update %s failed current=%s target=%s elapsed=%.3fs',
                          self._stage, self.current_version, decision.get('version'),
                          time.monotonic() - started)
            self._set_state('failed')
            self.failed.emit({'stage': self._stage, 'error': str(exc),
                              'decision': decision})
            return
        self._set_state('ready')
        self.ready.emit(result)

    def _installer_or_default(self):
        if self._installer is None:
            self._installer = platforms.installer()
            LOG.info('update installer selected type=%s', type(self._installer).__name__)
        return self._installer

    def _set_state(self, state):
        LOG.info('update state %s -> %s stage=%s', self.state, state, self._stage)
        self.state = state
        self.state_changed.emit(state)

    # -- "later" memory -------------------------------------------------------

    def is_deferred(self, decision):
        return decision.get('version') is not None and \
            config_mod.deferred_version(self.store) == decision.get('version')

    def defer(self, decision):
        if decision.get('version'):
            config_mod.save_deferred_version(self.store, decision['version'])
