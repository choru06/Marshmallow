"""Translate installer recovery status into read-only recovery-center guidance."""
import json
from pathlib import Path

MAX_STATUS = 16384
JOURNAL = {'none': '중단 기록 없음', 'interrupted': '중단된 작업 있음',
           'cleanup': '완료 후 정리 필요', 'invalid': '복구 기록 확인 불가'}
INSTALLATION = {'verified': '현재 설치본 검증됨', 'absent': '설치되지 않음',
                'invalid': '설치본 또는 기록 확인 불가', 'unverified': '현재 설치본 미확인'}
CHECKPOINT = {'verified': '이전 설치본 보관됨', 'identical': '현재 설치본과 동일',
              'absent': '보관된 설치본 없음', 'invalid': '체크포인트 확인 불가',
              'unverified': '체크포인트 미확인'}
COMMANDS = {'recover': 'python3 -B touch_session.py recover --standalone',
            'checkpoint': 'python3 -B touch_session.py checkpoint --standalone',
            'rollback-preview': 'python3 -B touch_session.py rollback --standalone'}
ADVICE = {
    'recover': '외부 배포 폴더에서 중단 작업을 먼저 미리보세요. 모든 셸과 앱을 닫은 뒤 기존 recover 절차를 사용하세요.',
    'inspect': '기록과 파일을 보존하고 직접 점검하세요. 자동 복구나 롤백을 실행하지 않습니다.',
    'checkpoint': '다음 업데이트 전에 외부 배포 폴더에서 현재 설치본 보관을 준비하세요.',
    'rollback-preview': '모든 셸과 앱을 닫고 외부 배포 폴더에서 롤백을 미리보세요. 현재 창에서는 적용하지 않습니다.',
    'none': '지금 표시된 상태에서는 권장되는 복구 명령이 없습니다.',
}


def status_command(root, python):
    return [python, '-E', '-s', '-B', str(Path(root) / 'touch_session.py'),
            'recovery-status', '--standalone']


def _unique_fields(pairs):
    # JSON's default last-wins behavior can hide contradictory status fields.
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON field')
        result[key] = value
    return result


def decode_status(raw):
    if not 0 < len(raw) <= MAX_STATUS:
        raise ValueError('invalid status size')
    try:
        data = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError) as error:
        raise ValueError('invalid status JSON') from error
    if (not isinstance(data, dict) or set(data) != {'schemaVersion', 'journal', 'installation',
            'checkpoint', 'optionalDriftCount', 'next'} or type(data['schemaVersion']) is not int
            or data['schemaVersion'] != 1):
        raise ValueError('invalid status schema')
    for key, allowed in [('journal', JOURNAL), ('installation', INSTALLATION),
                         ('checkpoint', CHECKPOINT), ('next', ADVICE)]:
        if not isinstance(data[key], str) or data[key] not in allowed:
            raise ValueError('invalid status enum')
    journal, installation, checkpoint = (data[key] for key in ('journal', 'installation', 'checkpoint'))
    count = data['optionalDriftCount']
    if installation == 'verified':
        if type(count) is not int or not 0 <= count <= 1:
            raise ValueError('invalid optional count')
    elif count is not None:
        raise ValueError('unexpected optional count')
    if journal != 'none':
        if installation != 'unverified' or checkpoint != 'unverified':
            raise ValueError('journal must take priority')
        expected = 'inspect' if journal == 'invalid' else 'recover'
    else:
        if installation == 'unverified' or checkpoint == 'unverified' or (checkpoint == 'identical' and installation != 'verified'):
            raise ValueError('inconsistent installation state')
        if installation == 'invalid' or checkpoint == 'invalid':
            expected = 'inspect'
        elif installation == 'verified' and checkpoint == 'verified':
            expected = 'rollback-preview'
        elif installation == 'verified' and checkpoint == 'absent':
            expected = 'checkpoint'
        else:
            expected = 'none'
    if data['next'] != expected:
        raise ValueError('inconsistent next action')
    return {'journal': JOURNAL[journal], 'installation': INSTALLATION[installation],
            'checkpoint': CHECKPOINT[checkpoint], 'optional': '선택 항목 변경: 미확인' if count is None
            else f'선택 항목 변경: {count}개', 'advice': ADVICE[expected],
            'command': COMMANDS.get(expected, '')}
