"""Bounded, sequential calculation notes; no code evaluation or external I/O."""
import re
from .core import calculate, MAX_INPUT

MAX_LINES = 128
MAX_SOURCE = 16384
NAME = r'[A-Za-z_][A-Za-z0-9_]{0,31}'
ASSIGN = re.compile(r'(' + NAME + r')\s*=\s*(.*)\Z', re.ASCII)
REF = re.compile(r'\$(' + NAME + r'|[1-9][0-9]{0,2})(?![A-Za-z0-9_])', re.ASCII)
# Permit full-width forms used by Korean IMEs without compatibility-expanding
# superscripts, circled digits or other characters into unintended numbers.
TRANSLATE = str.maketrans('０１２３４５６７８９＋－＊／（）％．，＝＄×÷−',
                         '0123456789+-*/()%.,=$*/-')
ALLOWED = re.compile(r'[0-9eE+*/()%.,\- \t]+\Z', re.ASCII)


def evaluate_notebook(source):
    if not isinstance(source, str) or len(source) > MAX_SOURCE:
        return {'rows': [], 'error': '계산 노트는 16,384자까지 입력할 수 있습니다.'}
    lines = source.split('\n')
    if len(lines) > MAX_LINES:
        return {'rows': [], 'error': '계산 노트는 128줄까지 입력할 수 있습니다.'}
    values = {}
    rows = []
    for number, raw in enumerate(lines, 1):
        expression = raw.split('#', 1)[0].translate(TRANSLATE).strip()
        row = {'line': number, 'kind': 'note', 'name': '', 'result': '', 'error': ''}
        rows.append(row)
        if not expression:
            continue
        assignment = ASSIGN.fullmatch(expression)
        name = assignment[1] if assignment else ''
        expression = assignment[2] if assignment else expression
        row['name'] = name
        row['kind'] = 'error'
        try:
            if name == 'ans':
                raise ValueError('ans는 이전 결과 전용입니다.')
            if len(expression) > MAX_INPUT:
                raise ValueError('식은 128자까지 입력할 수 있습니다.')

            def substitute(match):
                key = match[1]
                if key not in values:
                    raise ValueError('참조할 결과가 없습니다: $' + key)
                return ' (' + values[key] + ') '

            expanded = REF.sub(substitute, expression).strip()
            if not ALLOWED.fullmatch(expanded):
                raise ValueError('숫자, 연산자, 변수 참조($이름)를 확인하세요.')
            if len(expanded) > MAX_INPUT:
                raise ValueError('참조를 펼친 식은 128자까지 계산할 수 있습니다.')
            result = calculate(expanded)
            if not result['ok']:
                raise ValueError(result['error'])
            value = result['text']
        except ValueError as error:
            row['error'] = str(error)
            values.pop('ans', None)
            if name:
                values.pop(name, None)
        else:
            row['kind'] = 'result'
            row['result'] = value
            if name:
                values[name] = value
            values[str(number)] = value
            values['ans'] = value
    return {'rows': rows, 'error': ''}
