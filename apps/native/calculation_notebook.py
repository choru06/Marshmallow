"""Bounded, sequential calculation notes; no code evaluation or external I/O."""
import re
from .core import calculate, MAX_INPUT

MAX_LINES = 128
MAX_SOURCE = 16384
NAME = r'[A-Za-z_가-힣][A-Za-z0-9_가-힣]{0,31}'
ASSIGN = re.compile(r'(' + NAME + r')\s*=\s*(.*)\Z', re.ASCII)
REF = re.compile(r'\$(' + NAME + r'|[1-9][0-9]{0,2})(?![A-Za-z0-9_가-힣])', re.ASCII)
# Permit full-width forms used by Korean IMEs without compatibility-expanding
# superscripts, circled digits or other characters into unintended numbers.
TRANSLATE = str.maketrans('０１２３４５６７８９＋－＊／（）％．，＝＄×÷−',
                         '0123456789+-*/()%.,=$*/-')
# A label is allowed only with a literal explicit 원 suffix.
# Keep the boundary: an identifier, reference, or adjacent digit is not a currency token.
WON = re.compile(r'(?<![A-Za-z0-9_가-힣.$,])(?:' + NAME + r'[ \t]+)?'
                 r'([0-9][0-9,]*(?:\.[0-9]+)?)[ \t]*(십만|백만|천만|십억|백억|천억|십|백|천|만|억|조)?'
                 r'[ \t]*원(?![A-Za-z0-9_가-힣.$,])', re.ASCII)
# Powers of ten become one decimal exponent token, not extra arithmetic.
WON_EXPONENT = {unit: 'e' + str(i) for i, unit in enumerate(
    ('십', '백', '천', '만', '십만', '백만', '천만', '억', '십억', '백억', '천억', '조'), 1)}
ALLOWED = re.compile(r'[0-9eE+*/()%.,\- \t]+\Z', re.ASCII)


def _apply_row(values, row):
    name = row['name']
    if row['kind'] == 'error':
        values.pop('ans', None)
        if name:
            values.pop(name, None)
    elif row['kind'] == 'result':
        value = row['result']
        if name:
            values[name] = value
        values[str(row['line'])] = value
        values['ans'] = value


def evaluate_notebook(source):
    return _evaluate(source)


def _expression(raw):
    return raw.split('#', 1)[0].translate(TRANSLATE).strip()


def _evaluate(source, previous_lines=(), previous_rows=(), *,
              previous_calculations=(), calculations=None):
    if not isinstance(source, str) or len(source) > MAX_SOURCE:
        return {'rows': [], 'error': '계산 노트는 16,384자까지 입력할 수 있습니다.'}
    lines = source.split('\n')
    if len(lines) > MAX_LINES:
        return {'rows': [], 'error': '계산 노트는 128줄까지 입력할 수 있습니다.'}
    values = {}
    rows = []
    by_expression = None
    for raw, prior, row in zip(lines, previous_lines, previous_rows):
        if raw != prior and _expression(raw) != _expression(prior):
            break
        rows.append(dict(row))
        _apply_row(values, row)
    if calculations is not None:
        calculations.extend(previous_calculations[:len(rows)])
    for number, raw in enumerate(lines[len(rows):], len(rows) + 1):
        expression = _expression(raw)
        row = {'line': number, 'kind': 'note', 'name': '', 'result': '', 'error': ''}
        rows.append(row)
        if calculations is not None:
            calculations.append(None)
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

            expression = WON.sub(lambda match: ' ' + match[1] + WON_EXPONENT.get(match[2], '') + ' ', expression)
            expanded = REF.sub(substitute, expression).strip()
            if not ALLOWED.fullmatch(expanded):
                raise ValueError('숫자, 연산자, 변수 참조($이름)를 확인하세요.')
            if len(expanded) > MAX_INPUT:
                raise ValueError('참조를 펼친 식은 128자까지 계산할 수 있습니다.')
            if calculations is None:
                result = calculate(expanded)
                ok, value, error = result['ok'], result['text'], result['error']
            else:
                # Resolve and validate every reference first. Only the exact
                # expanded expression is a safe key, including after line
                # insertion, renaming or an earlier calculation failure.
                entry = previous_calculations[number - 1] if number <= len(previous_calculations) else None
                if entry is None or entry[0] != expanded:
                    # Build the temporary index only on a positional miss.
                    # The previous snapshot and this evaluation are bounded;
                    # deleted expressions never survive into the next snapshot.
                    if by_expression is None:
                        by_expression = {item[0]: item for item in previous_calculations if item is not None}
                    entry = by_expression.get(expanded)
                    if entry is None:
                        result = calculate(expanded)
                        entry = (expanded, result['ok'], result['text'], result['error'])
                        by_expression[expanded] = entry
                calculations[-1] = entry
                _, ok, value, error = entry
            if not ok:
                raise ValueError(error)
        except ValueError as error:
            row['error'] = str(error)
        else:
            row['kind'] = 'result'
            row['result'] = value
        _apply_row(values, row)
    return {'rows': rows, 'error': ''}

class NotebookEvaluator:
    """One window-local snapshot, with exact expanded-expression reuse."""
    def __init__(self):
        self._lines = ()
        self._rows = ()
        self._calculations = ()

    def evaluate(self, source):
        calculations = []
        result = _evaluate(source, self._lines, self._rows,
                           previous_calculations=self._calculations, calculations=calculations)
        if result['error']:
            self._lines = self._rows = self._calculations = ()
        else:
            self._lines = source.split('\n')
            # Never trust mutable rows returned to the caller/Qt bridge.
            self._rows = tuple(dict(row) for row in result['rows'])
            self._calculations = tuple(calculations)
        return result


def validate_notebook_source(source):
    if (not isinstance(source, str) or len(source) > MAX_SOURCE
            or len(source.split('\n')) > MAX_LINES
            or '\x00' in source or any(0xd800 <= ord(c) <= 0xdfff for c in source)):
        raise ValueError('notebook-limit')
    return source


def notebook_report(source):
    """A plain-text report calculated again from the exact supplied source."""
    validate_notebook_source(source)
    calculated = evaluate_notebook(source)
    if calculated['error']:
        raise ValueError('notebook-limit')
    lines = []
    for raw, row in zip(source.split('\n'), calculated['rows']):
        if row['kind'] == 'result':
            lines.append(raw + '    = ' + row['result'])
        elif row['kind'] == 'error':
            lines.append(raw + '    [오류] ' + row['error'])
        else:
            lines.append(raw)
    return '\n'.join(lines)
