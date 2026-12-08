# SPDX-License-Identifier: MIT
"""Explicit scoped-runtime discovery. Never enter, install or launch a guest."""
import hashlib
import json
import os
import re
import shutil

from .core import CompatError, SCOPED_ENGINES, command, scoped_target
from .identity import optional_fingerprint
from .inventory import MAX_OUTPUT, MAX_SECONDS, _query_clock, bounded_query

MAX_ROWS = 4096
TOTAL_SECONDS = 8.0


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True,
                                     separators=(',', ':'), allow_nan=False).encode('ascii')).hexdigest()


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate key')
        result[key] = value
    return result


def invalid_constant(value):
    raise ValueError('nonfinite number')


def structured(raw, kind):
    try:
        data = json.loads(raw, object_pairs_hook=unique, parse_constant=invalid_constant)
        if not isinstance(data, kind) or len(data) > MAX_ROWS:
            raise ValueError('unexpected shape')
        return data
    except (ValueError, RecursionError) as exc:
        raise CompatError('지원하는 조회 출력 형식을 확인할 수 없습니다.') from exc


def valid_scope(engine, name):
    if not isinstance(name, str):
        raise CompatError('환경 이름을 확인해 주세요.')
    scope, _ = scoped_target(engine, name + '/check')
    return scope


def bottle_rows(engine, raw):
    rows, invalid = [], 0
    for name, config in structured(raw, dict).items():
        try:
            valid_scope(engine, name)
            if not isinstance(config, dict):
                raise ValueError('invalid bottle')
            rows.append({'name': name, 'state': 'reported', 'evidence': digest(config)})
        except (ValueError, RecursionError):
            invalid += 1
    return sorted(rows, key=lambda r: r['name']), invalid


def program_rows(engine, scope, raw):
    rows, seen, invalid = {}, set(), 0
    for record in structured(raw, list):
        try:
            if not isinstance(record, dict):
                raise ValueError('invalid program')
            name = valid_scope(engine, record.get('name'))
            # A duplicated reported name is ambiguous even if one row is removed.
            if name in seen:
                rows.pop(name, None)
                invalid += 1
                continue
            seen.add(name)
            if record.get('removed') is True:
                continue
            if record.get('removed') is not None and record.get('removed') is not False:
                raise ValueError('unknown removed flag')
            path = record.get('path')
            if not isinstance(path, str) or not path or len(path) > 4096 or '\0' in path:
                raise ValueError('invalid program path')
            rows[name] = {'name': name, 'target': scope + '/' + name,
                          'engine': engine, 'evidence': digest(record)}
        except (ValueError, RecursionError):
            invalid += 1
    return sorted(rows.values(), key=lambda r: r['name']), invalid


def distrobox_rows(raw):
    lines = [line for line in raw.splitlines() if line.strip()]
    if not lines or [v.strip() for v in lines[0].split('|')] != ['ID', 'NAME', 'STATUS', 'IMAGE']:
        raise CompatError('Distrobox 목록 형식을 확인할 수 없습니다.')
    if len(lines) > MAX_ROWS + 1:
        raise CompatError('Distrobox 목록 한도를 초과했습니다.')
    rows, seen, invalid = {}, set(), 0
    for line in lines[1:]:
        try:
            identity, name, state, image = (part.strip() for part in line.split('|'))
            valid_scope('distrobox', name)
            if name in seen:
                rows.pop(name, None)
                invalid += 1
                continue
            seen.add(name)
            if not re.fullmatch(r'[0-9a-fA-F]{12,64}', identity) or not re.fullmatch(r'[A-Za-z0-9_./:@+-]{1,512}', image):
                raise ValueError('invalid container record')
            state = ('paused' if state.startswith('Paused') or state.endswith('(Paused)') else
                     'running' if state.startswith('Up ') or state == 'Up' else
                     'stopped' if state.startswith(('Exited', 'Created')) else 'unknown')
            rows[name] = {'name': name, 'state': state, 'image': image,
                          'evidence': digest([identity.lower(), name, image])}
        except ValueError:
            invalid += 1
    return sorted(rows.values(), key=lambda r: r['name']), invalid


def discover_scopes(engine, scope=None, *, lookup=shutil.which, runner=None):
    if engine not in SCOPED_ENGINES:
        raise CompatError('지원하는 환경 실행 엔진을 선택해 주세요.')
    if scope is not None:
        valid_scope(engine, scope)
    report = {'engine': engine, 'selected': scope, 'status': 'unknown', 'environments': [],
              'apps': [], 'invalid_count': 0, 'verification': 'reported-selectors-only'}
    if os.geteuid() == 0:
        return dict(report, status='root-refused')
    tool = {'bottles': 'bottles-cli', 'bottles-flatpak': 'flatpak', 'distrobox': 'distrobox'}[engine]
    try:
        binary = command(tool, lookup)
    except CompatError:
        return dict(report, status='command-missing')
    identity = optional_fingerprint(binary)
    if identity is None or not os.access(binary, os.X_OK):
        return dict(report, status='command-unavailable')
    prefix = (binary, 'run', '--command=bottles-cli', 'com.usebottles.bottles') if engine == 'bottles-flatpak' else (binary,)
    deadline = _query_clock() + TOTAL_SECONDS

    def query(*args):
        remaining = deadline - _query_clock()
        if remaining <= 0:
            return 'timeout', ''
        if optional_fingerprint(binary) != identity:
            return 'command-changed', ''
        status, raw = (bounded_query(prefix + args, timeout=min(remaining, MAX_SECONDS))
                       if runner is None else runner(prefix + args))
        if _query_clock() >= deadline:
            return 'timeout', ''
        if optional_fingerprint(binary) != identity:
            return 'command-changed', ''
        if not isinstance(raw, str) or len(raw.encode('utf-8', errors='replace')) > MAX_OUTPUT:
            return 'output-limit', ''
        return status, raw

    def environments():
        status, raw = query('list', '--no-color') if engine == 'distrobox' else query('--json', 'list', 'bottles')
        if status != 'ok':
            return status, [], 0
        try:
            rows, invalid = distrobox_rows(raw) if engine == 'distrobox' else bottle_rows(engine, raw)
        except CompatError:
            return 'invalid-output', [], 0
        return 'partial' if invalid else 'snapshot', rows, invalid

    status, rows, invalid = environments()
    if status not in ('snapshot', 'partial'):
        return dict(report, status=status)
    report.update(status=status, environments=rows, invalid_count=invalid, tool_evidence=digest(identity))
    selected = next((row for row in rows if row['name'] == scope), None)
    if scope is not None and selected is None:
        report['status'] = 'scope-not-reported' if status == 'snapshot' else 'unknown'
    elif scope is not None and engine != 'distrobox':
        state, raw = query('--json', 'programs', '-b', scope)
        if state != 'ok':
            return dict(report, status=state, environments=[], apps=[])
        try:
            apps, bad = program_rows(engine, scope, raw)
        except CompatError:
            return dict(report, status='invalid-output')
        after, latest, additional = environments()
        if after not in ('snapshot', 'partial'):
            return dict(report, status=after, environments=[], apps=[])
        if selected not in latest:
            return dict(report, status='scope-changed', environments=[], apps=[])
        report.update(status='partial' if invalid or bad or additional else 'snapshot',
                      apps=apps, invalid_count=invalid + bad + additional)
    if _query_clock() >= deadline:
        return dict(report, status='timeout', environments=[], apps=[])
    if optional_fingerprint(binary) != identity:
        return dict(report, status='command-changed', environments=[], apps=[])
    return report


def diagnose_scope(engine, target, *, lookup=shutil.which, query=None):
    if engine not in SCOPED_ENGINES:
        raise CompatError('지원하는 환경 실행 엔진을 선택해 주세요.')
    scope, _ = scoped_target(engine, target)
    data = (discover_scopes(engine, scope, lookup=lookup) if query is None else query(engine, scope))
    selected = next((row for row in data['environments'] if row['name'] == scope), None)
    status = 'unknown'
    if data['status'] in ('snapshot', 'partial') and selected:
        if engine == 'distrobox':
            status = 'scope-reported-command-unchecked'
        elif any(row['target'] == target for row in data['apps']):
            status = 'reported-program'
        elif data['status'] == 'snapshot':
            status = 'not-in-reported-programs'
    elif data['status'] == 'scope-not-reported':
        status = 'scope-not-reported'
    return {'engine': engine, 'target': target, 'status': status, 'observation': data['status'],
            'environment_state': selected['state'] if selected else None,
            'verification': 'reported-selectors-only'}


def register_scoped(store, snapshot, target, *, query=discover_scopes):
    engine = snapshot.get('engine')
    if engine not in SCOPED_ENGINES or snapshot.get('status') not in ('snapshot', 'partial'):
        raise CompatError('환경을 다시 조회해 주세요.')
    scope, program = scoped_target(engine, target)
    if scope != snapshot.get('selected'):
        raise CompatError('선택한 환경을 다시 조회해 주세요.')
    current = query(engine, scope)
    if (current['status'] not in ('snapshot', 'partial') or not snapshot.get('tool_evidence')
            or current.get('tool_evidence') != snapshot['tool_evidence']):
        raise CompatError('조회 상태 또는 도구가 변경되었습니다.')
    def scope_evidence(data):
        return next((row['evidence'] for row in data['environments'] if row['name'] == scope), None)
    old = scope_evidence(snapshot)
    if old is None or scope_evidence(current) != old:
        raise CompatError('환경이 변경되었습니다. 다시 조회해 주세요.')
    if engine != 'distrobox':
        def program_evidence(data):
            return next((row['evidence'] for row in data['apps'] if row['target'] == target), None)
        previous = program_evidence(snapshot)
        if previous is None or program_evidence(current) != previous:
            raise CompatError('프로그램 후보가 변경되었습니다. 다시 조회해 주세요.')
    return store.add((program + ' (' + scope + ')')[:120], engine, target, reuse_existing=True)
