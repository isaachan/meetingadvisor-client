"""Passive diagnostic sessions: local evidence, capped logs and ZIP export.

Diagnostic mode only observes existing capture paths. It never opens extra
audio streams or changes capture behavior. Each enabled run creates a directory
under the platform diagnostics root with environment metadata, a size-capped
JSONL event log, and an exportable manifest. Audio files, screenshots and chat
content are never written or exported.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import platform
import plistlib
import shutil
import subprocess
import sys
import threading
import time
import zipfile

from . import __version__
from . import config as config_mod
from . import platforms

LOG = logging.getLogger(__name__)

ROOT_ENV = 'GUI_DIAGNOSTICS_DIR'
SESSION_PREFIX = 'diag-'
META_FILENAME = 'meta.json'
ENVIRONMENT_FILENAME = 'environment.json'
LOG_FILENAME = 'diagnostics.jsonl'
MAX_LOG_BYTES = 8 * 1024 * 1024
MAX_LOG_SEGMENTS = 5
MAX_SESSIONS = 20
RETENTION_DAYS = 14
STATS_INTERVAL_S = 5.0
FEISHU_BUNDLES = ('com.electron.lark', 'com.electron.lark.iron')
FEISHU_HINTS = ('feishu', 'lark', '飞书')


def default_root() -> Path:
    override = os.environ.get(ROOT_ENV)
    return Path(override).expanduser() if override else platforms.diagnostics_root()


def _iso(epoch: float | None = None) -> str:
    stamp = time.time() if epoch is None else epoch
    return datetime.fromtimestamp(stamp, timezone.utc).isoformat(timespec='milliseconds')


def _atomic_json(path: Path, data: dict) -> None:
    temporary = path.with_name(f'.{path.name}.{os.getpid()}.tmp')
    try:
        with temporary.open('w', encoding='utf-8') as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2, default=str)
            handle.write('\n')
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _read_json(path: Path) -> dict | None:
    try:
        with path.open('r', encoding='utf-8') as handle:
            value = json.load(handle)
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _safe_session_name(value) -> bool:
    if not isinstance(value, str) or not value:
        return False
    return Path(value).name == value and value not in ('.', '..')


def _started_epoch(meta: dict, directory: Path) -> float:
    value = meta.get('started_epoch')
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            pass
    try:
        return directory.stat().st_mtime
    except OSError:
        return 0.0


def _read_arch(executable: Path) -> str | None:
    if sys.platform != 'darwin' or not executable.is_file() or not shutil.which('lipo'):
        return None
    try:
        result = subprocess.run(['lipo', '-archs', str(executable)],
                                capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() or None


def _feishu_apps() -> list[dict]:
    rows: list[dict] = []
    roots = [Path('/Applications'), Path.home() / 'Applications']
    for root in roots:
        try:
            candidates = sorted(root.glob('*.app'))
        except OSError:
            continue
        for app in candidates:
            info_path = app / 'Contents' / 'Info.plist'
            try:
                with info_path.open('rb') as handle:
                    info = plistlib.load(handle)
            except (OSError, plistlib.InvalidFileException, ValueError):
                continue
            if not isinstance(info, dict):
                continue
            bundle = str(info.get('CFBundleIdentifier') or '')
            name = str(info.get('CFBundleName') or info.get('CFBundleDisplayName') or app.stem)
            haystack = f'{bundle} {name} {app.name}'.lower()
            if bundle not in FEISHU_BUNDLES and not any(hint in haystack for hint in FEISHU_HINTS):
                continue
            executable = (app / 'Contents' / 'MacOS'
                          / str(info.get('CFBundleExecutable') or ''))
            rows.append({
                'path': str(app),
                'bundle_id': bundle,
                'name': name,
                'version': str(info.get('CFBundleShortVersionString') or ''),
                'build': str(info.get('CFBundleVersion') or ''),
                'minimum_system': str(info.get('LSMinimumSystemVersion') or ''),
                'channel': ('mas' if (app / 'Contents' / '_MASReceipt' / 'receipt').is_file()
                            else 'direct'),
                'arch': _read_arch(executable),
            })
    return rows


def _feishu_processes() -> list[dict]:
    if os.name != 'posix' or not shutil.which('ps'):
        return []
    try:
        result = subprocess.run(
            ['ps', '-axo', 'pid=,ppid=,etime=,comm='],
            capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return []
    rows: list[dict] = []
    for line in result.stdout.splitlines():
        parts = line.split(None, 3)
        if len(parts) < 4:
            continue
        pid, ppid, etime, command = parts
        lowered = command.lower()
        if any(hint in lowered for hint in FEISHU_HINTS):
            rows.append({'pid': pid, 'ppid': ppid, 'etime': etime,
                         'command': command})
    return rows


def collect_environment(app_version: str | None = None) -> dict:
    """Snapshot non-sensitive runtime and Feishu installation details."""
    return {
        'captured_at': _iso(),
        'app_version': app_version or __version__,
        'frozen': bool(getattr(sys, 'frozen', False)),
        'platform': sys.platform,
        'release': platform.release(),
        'machine': platform.machine(),
        'python': platform.python_version(),
        'pid': os.getpid(),
        'feishu_apps': _feishu_apps(),
        'feishu_processes': _feishu_processes(),
    }


class _CappedJsonl:
    """Append-only JSONL writer with size rotation inside one session folder."""

    def __init__(self, directory: Path, filename: str = LOG_FILENAME, *,
                 max_bytes: int = MAX_LOG_BYTES,
                 max_segments: int = MAX_LOG_SEGMENTS):
        self.directory = directory
        self.path = directory / filename
        self.max_bytes = max(1024, int(max_bytes))
        self.max_segments = max(1, int(max_segments))
        self._lock = threading.Lock()
        self._handle = None
        self._size = 0
        with self._lock:
            self._open_locked()

    def _open_locked(self) -> None:
        if self.path.exists() and self.path.stat().st_size >= self.max_bytes:
            self._rotate_locked()
        self._handle = self.path.open('a', encoding='utf-8')
        self._size = self.path.stat().st_size

    def _rotate_locked(self) -> None:
        self._close_locked()
        if self.max_segments <= 1:
            self.path.unlink(missing_ok=True)
            return
        last = self.path.with_name(f'{self.path.name}.{self.max_segments - 1}')
        last.unlink(missing_ok=True)
        for index in range(self.max_segments - 2, 0, -1):
            source = self.path.with_name(f'{self.path.name}.{index}')
            destination = self.path.with_name(f'{self.path.name}.{index + 1}')
            if source.exists():
                destination.unlink(missing_ok=True)
                source.replace(destination)
        if self.path.exists():
            first = self.path.with_name(f'{self.path.name}.1')
            first.unlink(missing_ok=True)
            self.path.replace(first)

    def _close_locked(self) -> None:
        if self._handle is not None:
            try:
                self._handle.close()
            except OSError:
                pass
            self._handle = None

    def write(self, line: str) -> None:
        data = line + '\n'
        size = len(data.encode('utf-8'))
        with self._lock:
            if self._handle is None:
                return
            if self._size > 0 and self._size + size > self.max_bytes:
                self._rotate_locked()
                self._handle = self.path.open('a', encoding='utf-8')
                self._size = 0
            self._handle.write(data)
            self._handle.flush()
            self._size += size

    def close(self) -> None:
        with self._lock:
            self._close_locked()


class DiagnosticsManager:
    """Own passive diagnostic sessions for one GUI process."""

    def __init__(self, store, *, root: Path | None = None,
                 capture_root: Path | None = None, log_dir: Path | None = None,
                 app_version: str | None = None, environment_collector=None,
                 clock=time.time, max_log_bytes: int = MAX_LOG_BYTES,
                 max_log_segments: int = MAX_LOG_SEGMENTS,
                 max_sessions: int = MAX_SESSIONS,
                 retention_days: int = RETENTION_DAYS,
                 stats_interval_s: float = STATS_INTERVAL_S):
        self.store = store
        self.root = Path(root) if root is not None else default_root()
        self.capture_root = (Path(capture_root) if capture_root is not None
                             else platforms.capture_root())
        self.log_dir = Path(log_dir) if log_dir is not None else platforms.log_root()
        self.app_version = app_version or __version__
        self.environment_collector = environment_collector or (
            lambda: collect_environment(self.app_version))
        self.clock = clock
        self.max_log_bytes = max_log_bytes
        self.max_log_segments = max_log_segments
        self.max_sessions = max_sessions
        self.retention_days = retention_days
        self.stats_interval_s = stats_interval_s
        self.enabled = False
        self._lock = threading.RLock()
        self._log: _CappedJsonl | None = None
        self._session_dir: Path | None = None
        self._meta: dict | None = None
        self._last_session_dir: Path | None = None
        self._current_capture: str | None = None
        self._last_stats: dict | None = None
        self._last_stats_at = 0.0
        self._last_state_key = None
        self._recovered = False

    # -- lifecycle ------------------------------------------------------------

    def recover_interrupted(self) -> None:
        with self._lock:
            self._recover_locked()

    def _recover_locked(self) -> None:
        if self._recovered:
            return
        self._recovered = True
        latest: tuple[float, Path] | None = None
        try:
            directories = [path for path in self.root.iterdir() if path.is_dir()]
        except OSError:
            directories = []
        for directory in directories:
            if not directory.name.startswith(SESSION_PREFIX):
                continue
            meta = _read_json(directory / META_FILENAME) or {}
            if meta.get('status') == 'active' and directory != self._session_dir:
                meta['status'] = 'interrupted'
                meta['interrupted_at'] = _iso()
                try:
                    _atomic_json(directory / META_FILENAME, meta)
                except OSError:
                    LOG.warning('cannot mark interrupted diagnostic session', exc_info=True)
            stamp = _started_epoch(meta, directory)
            if latest is None or stamp > latest[0]:
                latest = (stamp, directory)
        if latest is not None:
            self._last_session_dir = latest[1]

    def resume_if_enabled(self) -> bool:
        if not config_mod.diagnostics_enabled(self.store):
            return False
        try:
            self.start(persist=False, reuse_interrupted=True)
        except OSError:
            LOG.exception('failed to resume diagnostic session')
            return False
        return True

    def start(self, *, persist: bool = True,
              reuse_interrupted: bool = False) -> Path:
        with self._lock:
            if self._log is not None and self._session_dir is not None:
                return self._session_dir
            self._recover_locked()
            self._prune_locked()
            self.root.mkdir(parents=True, exist_ok=True)
            now = self.clock()
            directory: Path | None = None
            meta: dict | None = None
            resumed = False
            if reuse_interrupted and self._last_session_dir is not None:
                previous = _read_json(self._last_session_dir / META_FILENAME) or {}
                if previous.get('status') == 'interrupted':
                    directory = self._last_session_dir
                    meta = previous
                    meta['status'] = 'active'
                    meta['pid'] = os.getpid()
                    meta['resumed_at'] = _iso(now)
                    meta['resume_count'] = int(meta.get('resume_count') or 0) + 1
                    resumed = True
            if directory is None or meta is None:
                stamp = time.strftime('%Y%m%d-%H%M%S', time.gmtime(now))
                base = f'{SESSION_PREFIX}{stamp}-{os.getpid()}'
                directory = self.root / base
                suffix = 1
                while directory.exists():
                    suffix += 1
                    directory = self.root / f'{base}-{suffix}'
                directory.mkdir(parents=True)
                meta = {
                    'session': directory.name,
                    'status': 'active',
                    'created_at': _iso(now),
                    'started_epoch': now,
                    'pid': os.getpid(),
                    'app_version': self.app_version,
                    'platform': sys.platform,
                    'capture_sessions': [],
                }
            environment = self._collect_environment()
            _atomic_json(directory / ENVIRONMENT_FILENAME, environment)
            _atomic_json(directory / META_FILENAME, meta)
            log = _CappedJsonl(directory, LOG_FILENAME,
                               max_bytes=self.max_log_bytes,
                               max_segments=self.max_log_segments)
            self._session_dir = directory
            self._meta = meta
            self._log = log
            self.enabled = True
            if persist:
                config_mod.save_diagnostics_enabled(self.store, True)
            self._install_recorder_sink()
            if resumed:
                self._emit('session', 'resumed', app_version=self.app_version,
                           pid=os.getpid(), platform=sys.platform,
                           resume_count=meta.get('resume_count'))
            else:
                self._emit('session', 'started', app_version=self.app_version,
                           pid=os.getpid(), platform=sys.platform)
            return directory

    def stop(self, *, clear_config: bool = True, status: str = 'completed') -> Path | None:
        with self._lock:
            if self._log is None:
                self.enabled = False
                if clear_config:
                    config_mod.save_diagnostics_enabled(self.store, False)
                self._clear_recorder_sink()
                return None
            self._emit('session', 'stopped', status=status)
            self._clear_recorder_sink()
            self._log.close()
            self._log = None
            directory = self._session_dir
            if directory is not None and self._meta is not None:
                self._meta['status'] = status
                self._meta['ended_at'] = _iso()
                try:
                    _atomic_json(directory / META_FILENAME, self._meta)
                except OSError:
                    LOG.warning('cannot finalize diagnostic metadata', exc_info=True)
            self._session_dir = None
            self._meta = None
            self._current_capture = None
            self._last_stats = None
            self._last_state_key = None
            if directory is not None:
                self._last_session_dir = directory
            self.enabled = False
            if clear_config:
                config_mod.save_diagnostics_enabled(self.store, False)
            return directory

    def close_for_exit(self) -> None:
        """Finalize the active session but keep the enabled preference."""
        with self._lock:
            self.stop(clear_config=False)

    # -- evidence -------------------------------------------------------------

    def _collect_environment(self) -> dict:
        try:
            value = self.environment_collector()
        except Exception as exc:  # noqa: BLE001 - never break diagnostics
            LOG.warning('environment snapshot failed', exc_info=True)
            value = {'error': str(exc), 'app_version': self.app_version}
        if not isinstance(value, dict):
            value = {'value': value}
        return value

    def _refresh_environment_locked(self) -> None:
        if self._session_dir is None or self._meta is None:
            return
        environment = self._collect_environment()
        try:
            _atomic_json(self._session_dir / ENVIRONMENT_FILENAME, environment)
            self._save_meta_locked()
        except OSError:
            LOG.warning('cannot refresh diagnostic environment', exc_info=True)

    def _save_meta_locked(self) -> None:
        if self._session_dir is None or self._meta is None:
            return
        _atomic_json(self._session_dir / META_FILENAME, self._meta)

    def capture_started(self, session_id: str, *, mic: bool = True) -> None:
        with self._lock:
            if self._log is None:
                return
            self._current_capture = session_id
            self._last_stats = None
            self._last_stats_at = 0.0
            self._last_state_key = None
            if self._meta is not None:
                sessions = self._meta.setdefault('capture_sessions', [])
                if session_id not in sessions:
                    sessions.append(session_id)
                self._refresh_environment_locked()
            self._emit('capture', 'started', session_id=session_id, mic=bool(mic))

    def capture_finished(self, session_id: str, result: dict) -> None:
        with self._lock:
            if self._log is None:
                return
            result = result if isinstance(result, dict) else {}
            self._emit(
                'capture', 'finished', session_id=session_id,
                exit_code=result.get('exit_code'), error=result.get('error'),
                summary=result.get('summary'), sources=result.get('sources'))
            if self._current_capture == session_id:
                self._current_capture = None
            self._last_stats = None
            self._last_state_key = None

    def record_stats(self, stats: dict) -> None:
        now = time.monotonic()
        with self._lock:
            if self._log is None:
                return
            self._last_stats = stats
            sources = stats.get('sources') or {}
            state_key = (
                stats.get('state'), stats.get('session_id'),
                tuple(sorted(
                    (sid, bool(row.get('connected')), bool(row.get('stopped')),
                     row.get('exit_code'))
                    for sid, row in sources.items()
                    if isinstance(row, dict)
                )),
            )
            changed = state_key != self._last_state_key
            if not changed and now - self._last_stats_at < self.stats_interval_s:
                return
            self._last_stats_at = now
            self._last_state_key = state_key
            self._emit('capture', 'stats', stats=stats)

    def mark_heard(self) -> bool:
        with self._lock:
            if self._log is None:
                return False
            self._emit('marker', 'heard_remote_audio',
                       capture_session=self._current_capture,
                       capture_stats=self._last_stats)
            return True

    # -- export ---------------------------------------------------------------

    def has_exportable(self) -> bool:
        with self._lock:
            if self._session_dir is not None or self._last_session_dir is not None:
                return True
            self._recover_locked()
            return self._last_session_dir is not None

    def default_export_path(self, now: float | None = None) -> Path:
        downloads = Path.home() / 'Downloads'
        target_dir = downloads if downloads.is_dir() else Path.home()
        stamp = time.strftime('%Y%m%d-%H%M%S',
                              time.localtime(time.time() if now is None else now))
        return target_dir / f'MeetingAdvisor-diagnostics-{stamp}.zip'

    def export(self, destination: Path | str) -> Path:
        destination = Path(destination)
        with self._lock:
            directory = self._session_dir
            if directory is None:
                if not self._recovered:
                    self._recover_locked()
                directory = self._last_session_dir
            if directory is None or not directory.is_dir():
                raise RuntimeError('没有可导出的诊断记录')
            if self._log is not None and directory == self._session_dir:
                self._emit('session', 'exported', filename=destination.name)
            meta = self._read_meta_for(directory)
            capture_sessions = list(meta.get('capture_sessions') or [])
            if self._current_capture and self._current_capture not in capture_sessions:
                capture_sessions.append(self._current_capture)
            destination.parent.mkdir(parents=True, exist_ok=True)
            included: list[str] = []
            with zipfile.ZipFile(destination, 'w', zipfile.ZIP_DEFLATED) as archive:
                for path in sorted(directory.iterdir()):
                    if not path.is_file() or path.suffix.lower() == '.wav':
                        continue
                    arcname = f'diagnostics/{path.name}'
                    archive.write(path, arcname)
                    included.append(arcname)
                for session_id in capture_sessions:
                    if not _safe_session_name(session_id):
                        continue
                    events = self.capture_root / session_id / 'events.jsonl'
                    if not events.is_file():
                        continue
                    arcname = f'captures/{session_id}/events.jsonl'
                    archive.write(events, arcname)
                    included.append(arcname)
                if self.log_dir.is_dir():
                    for pattern in ('gui.log*', 'gui-fatal.log*'):
                        for path in sorted(self.log_dir.glob(pattern)):
                            if not path.is_file() or path.name in included:
                                continue
                            arcname = f'logs/{path.name}'
                            archive.write(path, arcname)
                            included.append(arcname)
                manifest = {
                    'format': 1,
                    'created_at': _iso(),
                    'app_version': self.app_version,
                    'session': directory.name,
                    'status': meta.get('status'),
                    'files': included,
                    'capture_sessions': [sid for sid in capture_sessions
                                         if _safe_session_name(sid)],
                    'excluded': ['wav audio', 'window screenshots', 'chat content'],
                }
                archive.writestr('manifest.json',
                                 json.dumps(manifest, ensure_ascii=False, indent=2))
            try:
                if directory == self._session_dir and self._meta is not None:
                    self._meta['exported_at'] = _iso()
                    self._save_meta_locked()
                else:
                    meta['exported_at'] = _iso()
                    _atomic_json(directory / META_FILENAME, meta)
            except OSError:
                LOG.warning('cannot record diagnostic export metadata', exc_info=True)
            return destination

    @staticmethod
    def _read_meta_for(directory: Path) -> dict:
        return _read_json(directory / META_FILENAME) or {}

    # -- internals ------------------------------------------------------------

    def _prune_locked(self) -> None:
        try:
            directories = [path for path in self.root.iterdir()
                           if path.is_dir() and path.name.startswith(SESSION_PREFIX)]
        except OSError:
            return
        if not directories:
            return
        cutoff = time.time() - self.retention_days * 86_400
        entries: list[tuple[float, Path]] = []
        for directory in directories:
            meta = _read_json(directory / META_FILENAME) or {}
            entries.append((_started_epoch(meta, directory), directory))
        entries.sort(key=lambda item: item[0], reverse=True)
        keep = set()
        for index, (stamp, directory) in enumerate(entries):
            if (index == 0 or stamp >= cutoff) and index < self.max_sessions:
                keep.add(directory)
        for _stamp, directory in entries:
            if directory in keep or directory == self._session_dir:
                continue
            try:
                shutil.rmtree(directory)
            except OSError:
                continue

    def _install_recorder_sink(self) -> None:
        try:
            from recorder import diagnostics as recorder_diagnostics
        except ImportError:
            return
        recorder_diagnostics.set_sink(self._recorder_sink)

    @staticmethod
    def _clear_recorder_sink() -> None:
        try:
            from recorder import diagnostics as recorder_diagnostics
        except ImportError:
            return
        recorder_diagnostics.set_sink(None)

    def _recorder_sink(self, record: dict) -> None:
        with self._lock:
            log = self._log
            if log is None:
                return
            try:
                log.write(json.dumps(record, ensure_ascii=False, default=str))
            except OSError:
                LOG.warning('cannot write recorder diagnostic event', exc_info=True)

    def _emit(self, category: str, name: str, /, **fields) -> None:
        record = dict(fields)
        record.update({
            'wall': _iso(),
            'mono': round(time.monotonic(), 3),
            'category': category,
            'event': name,
        })
        with self._lock:
            log = self._log
            if log is None:
                return
            try:
                log.write(json.dumps(record, ensure_ascii=False, default=str))
            except OSError:
                LOG.warning('cannot write diagnostic event', exc_info=True)
