"""Session discovery payload normalization (framework-free).

/gui/sessions responses are validated and normalized into a display model:
user {open_id, name, email} + sessions [{session_id, meeting_no, title, phase,
started_at, recorder_command_args|null}].
"""
import re

from .api import NetworkError

KNOWN_PHASES = ('waiting', 'running', 'paused', 'draining')
ARGS_KEYS = {'session', 'event', 'url', 'token', 'mic'}
MEETING_ID = re.compile(r'^[0-9]{1,64}$')


def normalize_sessions(payload):
    if not isinstance(payload, dict):
        raise NetworkError('sessions payload must be an object')
    user = payload.get('user') or {}
    if not isinstance(user, dict) or not user.get('open_id'):
        raise NetworkError('sessions payload missing user identity')
    raw_sessions = payload.get('sessions')
    if not isinstance(raw_sessions, list):
        raise NetworkError('sessions payload missing sessions list')
    sessions = []
    for item in raw_sessions:
        session = _normalize_item(item)
        if session is not None:
            sessions.append(session)
    return {'user': {'open_id': user.get('open_id'), 'name': user.get('name'),
                     'email': user.get('email')},
            'sessions': sessions}


def _normalize_item(item):
    if not isinstance(item, dict):
        return None
    session_id = item.get('session_id')
    phase = item.get('phase')
    if not isinstance(session_id, str) or not session_id or phase not in KNOWN_PHASES:
        return None
    args = item.get('recorder_command_args')
    if args is not None:
        if not isinstance(args, dict) or not ARGS_KEYS <= set(args):
            return None
    vc_meeting_id = item.get('vc_meeting_id')
    if not isinstance(vc_meeting_id, str) or not MEETING_ID.fullmatch(vc_meeting_id):
        vc_meeting_id = None
    return {'session_id': session_id,
            'meeting_no': item.get('meeting_no') or '',
            'title': item.get('title') or session_id,
            'phase': phase,
            'activation': 'auto' if item.get('activation') == 'auto' else 'manual',
            'started_at': item.get('started_at'),
            'vc_meeting_id': vc_meeting_id,
            'recorder_command_args': args}
