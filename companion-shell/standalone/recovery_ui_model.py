"""Read-only recovery UI model, independent of Qt and user settings."""
import json
import unicodedata
from pathlib import Path

from session_start_guard import session_key, status

MAX_REPORT = 65536
LABELS = {'pass': '정상', 'fail': '필수 확인', 'warn': '선택 확인', 'skip': '미확인'}


class RecoverySession:
    def __init__(self, runtime, display):
        self.runtime = Path(runtime)
        self.display = Path(display)
        self.key = session_key(self.display)

    def snapshot(self):
        try:
            if session_key(self.display) != self.key:
                return 'unavailable', None
            result = status(self.runtime, self.key)
            # The compositor may have replaced its socket while the guard
            # read the old session's startup history. Do not publish that
            # history or authorize retry for a retired session.
            if session_key(self.display) != self.key:
                return 'unavailable', None
            return result
        except (OSError, ValueError, OverflowError):
            return 'unavailable', None

    def can_retry(self):
        return self.snapshot()[0] in ('ready', 'blocked')


def retry_command(directory):
    return ['/bin/sh', str(Path(directory) / 'start.sh'), '--retry']


def _unique_fields(pairs):
    # JSON's default last-wins behavior can hide contradictory status fields.
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON field')
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError('nonstandard JSON constant')


def _display_text(value):
    # Preserve normal multilingual text, including emoji joiners. Reject
    # embedded line breaks, directional overrides and isolated surrogates.
    return (isinstance(value, str) and len(value) <= 4096
            and not any(unicodedata.category(c) in ('Cc', 'Cs', 'Zl', 'Zp')
                        or ord(c) in (0x061c, 0x200e, 0x200f)
                        or 0x202a <= ord(c) <= 0x202e or 0x2066 <= ord(c) <= 0x2069
                        for c in value))


def parse_report(raw, code):
    if type(code) is not int or code not in (0, 1) or not 0 < len(raw) <= MAX_REPORT:
        raise ValueError('invalid diagnostic output')
    try:
        value = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_fields,
                           parse_constant=_reject_constant)
    except (UnicodeError, ValueError, RecursionError) as error:
        raise ValueError('invalid diagnostic JSON') from error
    if (not isinstance(value, dict) or type(value.get('schema_version')) is not int or
            value['schema_version'] != 1 or type(value.get('ok')) is not bool or
            not isinstance(value.get('checks'), list) or not 1 <= len(value['checks']) <= 64):
        raise ValueError('invalid diagnostic schema')
    lines = []
    counts = dict.fromkeys(LABELS, 0)
    for item in value['checks']:
        if not isinstance(item, dict) or not isinstance(item.get('status'), str) or item['status'] not in LABELS:
            raise ValueError('invalid check')
        for field in ('title', 'message', 'hint'):
            if not _display_text(item.get(field)):
                raise ValueError('invalid check text')
        kind = item['status']
        counts[kind] += 1
        lines.append(f"[{LABELS[kind]}] {item['title']} · {item['message']}")
        if item['hint'] and kind != 'pass':
            lines.append('  → ' + item['hint'])
    ok = counts['fail'] == 0
    if value['ok'] != ok or code != int(not ok):
        raise ValueError('inconsistent diagnostic status')
    return (f"필수 확인 {counts['fail']}개 · 선택 확인 {counts['warn']}개 · 미확인 {counts['skip']}개\n\n"
            + '\n\n'.join(lines))

def report_copy_text(report, expected, ready):
    """Copy only the exact, successfully decoded report the user saw."""
    if ready is not True or not isinstance(report, str) or not report or expected != report:
        return None
    return report
