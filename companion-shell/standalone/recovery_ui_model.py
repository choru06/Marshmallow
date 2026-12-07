"""Read-only recovery UI model, independent of Qt and user settings."""
import json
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
            return status(self.runtime, self.key)
        except (OSError, ValueError, OverflowError):
            return 'unavailable', None

    def can_retry(self):
        return self.snapshot()[0] in ('ready', 'blocked')


def retry_command(directory):
    return ['/bin/sh', str(Path(directory) / 'start.sh'), '--retry']


def parse_report(raw, code):
    if code not in (0, 1) or not 0 < len(raw) <= MAX_REPORT:
        raise ValueError('invalid diagnostic output')
    try:
        value = json.loads(raw.decode('utf-8'))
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
            if not isinstance(item.get(field), str) or len(item[field]) > 4096 or any(ord(c) < 32 for c in item[field]):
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

