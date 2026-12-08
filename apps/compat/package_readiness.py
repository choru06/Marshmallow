# SPDX-License-Identifier: MIT
"""Explicit bounded package readiness observations, not an execution gate."""
import os
from pathlib import Path
import shutil
import stat

from .core import CompatError, FLATPAK, PACKAGE, checked_file, command, valid_flatpak_ref, valid_id
from .identity import optional_fingerprint
from .inspect import inspect_file
from .inventory import (MAX_SECONDS, MAX_OUTPUT, _query_clock, android_inventory,
                        bounded_query, flatpak_inventory, waydroid_status)

ENGINES = ('waydroid', 'android', 'apk', 'flatpak', 'flatpak-user', 'flatpak-system')
TOTAL_SECONDS = 8.0
HOST_ABI = {'x86_64': 'x86_64', 'x86': 'x86', 'aarch64': 'arm64-v8a',
            'arm': 'armeabi-v7a', 'armv7l': 'armeabi-v7a', 'riscv64': 'riscv64'}


def wayland_hint(environ):
    # Observe metadata only; don't connect to the compositor or consume an FD.
    if 'WAYLAND_SOCKET' in environ:
        return 'inherited-fd-unchecked'
    display = environ.get('WAYLAND_DISPLAY', 'wayland-0')
    if (not isinstance(display, str) or not 0 < len(display) <= 4096
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in display)):
        return 'invalid-environment'
    path = Path(display)
    if not path.is_absolute():
        runtime = environ.get('XDG_RUNTIME_DIR', '')
        if (display in ('.', '..') or '/' in display or not os.path.isabs(runtime)
                or len(runtime) > 4096 or '\0' in runtime):
            return 'invalid-environment' if runtime or '/' in display else 'not-observed'
        path = Path(runtime) / display
    try:
        return 'socket-observed' if stat.S_ISSOCK(path.stat().st_mode) else 'not-observed'
    except (OSError, ValueError):
        return 'not-observed'


def observed_path(paths, predicate):
    for path in paths:
        try:
            if predicate(Path(path).stat().st_mode):
                return 'observed'
        except OSError:
            pass
    return 'not-observed'


def android_host_hints(environ):
    return {'wayland': wayland_hint(environ),
            'binder': observed_path(('/dev/binder', '/dev/anbox-binder', '/dev/binderfs/binder',
                                     '/dev/binderfs/anbox-binder'), stat.S_ISCHR),
            'default_system_image': observed_path(('/var/lib/waydroid/images/system.img',), stat.S_ISREG),
            'default_vendor_image': observed_path(('/var/lib/waydroid/images/vendor.img',), stat.S_ISREG)}


def runtime_ref(value):
    if not isinstance(value, str) or len(value) > 4096:
        raise CompatError('Flatpak 런타임 참조가 올바르지 않습니다.')
    value = value.strip()
    if value.count('/') == 2:
        value = 'runtime/' + value
    if not value.startswith('runtime/'):
        raise CompatError('Flatpak 런타임 참조가 올바르지 않습니다.')
    return 'runtime/' + valid_flatpak_ref('app/' + value[8:])[4:]


def flatpak_runtime(binary, row, query):
    scope = row['engine'].removeprefix('flatpak-')
    ref = row['target']
    status, raw = query((binary, 'info', '--' + scope, '--show-runtime', ref))
    if status != 'ok':
        return {'status': 'unknown', 'observation': status, 'ref': None, 'scope': scope}
    try:
        runtime = runtime_ref(raw)
    except CompatError:
        return {'status': 'unknown', 'observation': 'invalid-runtime-ref', 'ref': None, 'scope': scope}
    status, raw = query((binary, 'list', '--runtime', '--' + scope, '--columns=ref:full'))
    report = {'status': 'unknown', 'observation': status, 'ref': runtime, 'scope': scope}
    if status != 'ok':
        return report
    refs, invalid = set(), 0
    for i, line in enumerate(raw.splitlines()):
        if not line.strip() or (i == 0 and line.strip() == 'Ref'):
            continue
        try:
            refs.add(runtime_ref(line))
        except CompatError:
            invalid += 1
    report['observation'] = 'partial' if invalid else 'ok'
    if runtime in refs:
        report['status'] = 'reported-in-selected-scope'
    elif not invalid:
        report['status'] = 'not-in-selected-scope'
    return report


def flatpak_readiness(engine, target, binary, query):
    exact = engine != 'flatpak'
    required = (engine.removeprefix('flatpak-'),) if exact else ('user', 'system')
    data = flatpak_inventory(lambda _: binary, query, scopes=required)
    scopes = data['sources']
    matches = [{'engine': row['engine'], 'target': row['target']} for row in data['apps']
               if (row['engine'] == engine and row['target'] == target if exact else row['app_id'] == target)]
    complete = all(scopes.get(scope, {}).get('status') == 'ok' for scope in required)
    selected = None
    if exact and matches:
        status = 'reported-ref'
        selected = matches[0]
    elif not exact and len(matches) > 1:
        status = 'multiple-reported-refs'
    elif not complete:
        status = 'incomplete-scope-observation'
    elif matches:
        status = 'single-reported-ref'
        selected = matches[0]
    else:
        status = 'not-in-reported-refs'
    return {'status': status, 'sources': scopes, 'matches': matches,
            'suggested_route': selected if not exact else None,
            'runtime': flatpak_runtime(binary, selected, query) if selected else None}


def readiness(engine, target=None, *, lookup=shutil.which, runner=None, environ=None):
    """Only explicit status/list/info queries. No install, launch or service changes.

    Results are observations, not proof of complete installation, ABI support,
    permission to run or future state. Never use them to auto-select a launch.
    """
    if engine not in ENGINES:
        raise CompatError('지원하는 패키지 준비 진단을 선택해 주세요.')
    apk = None
    path = before = None
    if engine == 'waydroid':
        if target is not None:
            raise CompatError('Waydroid 상태 진단에는 앱 대상을 지정하지 않습니다.')
    elif engine == 'apk':
        path = str(checked_file(target, {'.apk'}))
        before = optional_fingerprint(path)
        detail = inspect_file(path)
        if before is None or optional_fingerprint(path) != before or detail['format'] != 'apk-candidate':
            raise CompatError('APK 후보의 구조 또는 파일 식별 정보를 확인할 수 없습니다.')
        abis = detail['android_native_abis']
        host = detail['host_architecture']
        exact = HOST_ABI.get(host)
        hint = ('no-native-abi-reported' if not abis else 'host-abi-unknown' if exact is None else
                'exact-host-abi-reported' if exact in abis else 'no-exact-host-abi-reported')
        apk = {'native_abis': abis, 'host_architecture': host, 'abi_hint': hint,
               'verification': 'central-directory-and-host-hint-only'}
        target = path
    elif engine == 'android':
        valid_id(PACKAGE, target)
    elif engine == 'flatpak':
        valid_id(FLATPAK, target)
    else:
        valid_flatpak_ref(target)
    report = {'engine': engine, 'target': target, 'status': 'unknown',
              'verification': 'read-only-observation', 'session_start_hint': None,
              'documentation': ('https://docs.waydro.id/usage/install-on-desktops' if engine in ENGINES[:3]
                                else 'https://docs.flatpak.org/en/latest/flatpak-command-reference.html')}
    if engine in ENGINES[:3]:
        report['host_hints'] = android_host_hints(os.environ if environ is None else environ)
    if apk is not None:
        report['apk'] = apk
    if os.geteuid() == 0:
        return dict(report, status='root-refused')
    try:
        binary = command('waydroid' if engine in ENGINES[:3] else 'flatpak', lookup)
    except CompatError:
        return dict(report, status='command-missing')
    identity = optional_fingerprint(binary)
    if identity is None or not os.access(binary, os.X_OK):
        return dict(report, status='command-unavailable')
    deadline = _query_clock() + TOTAL_SECONDS

    def query(argv):
        remaining = deadline - _query_clock()
        if remaining <= 0:
            return 'timeout', ''
        if optional_fingerprint(binary) != identity:
            return 'command-changed', ''
        status, raw = (bounded_query(argv, timeout=min(MAX_SECONDS, remaining))
                       if runner is None else runner(argv))
        if _query_clock() >= deadline:
            return 'timeout', ''
        if optional_fingerprint(binary) != identity:
            return 'command-changed', ''
        if not isinstance(raw, str) or len(raw.encode('utf-8', errors='replace')) > MAX_OUTPUT:
            return 'output-limit', ''
        return status, raw

    if engine in ('waydroid', 'apk'):
        state = waydroid_status(lambda _: binary, query)
        result = dict(state)
        result.pop('verification', None)
        if (engine == 'waydroid' and state.get('session') == 'STOPPED' and state.get('container') == 'RUNNING'
                and report['host_hints']['wayland'] == 'socket-observed'):
            result['session_start_hint'] = 'waydroid session start'
    elif engine == 'android':
        inventory = android_inventory(lambda _: binary, query)
        found = any(row['target'] == target for row in inventory['apps'])
        status = ('reported-app' if found else 'not-in-reported-apps'
                  if inventory['status'] == 'reported-apps' else 'unknown')
        result = {'status': status, 'observation': inventory['status'],
                  'session_status': inventory.get('session_status'),
                  'invalid_count': inventory.get('invalid_count', 0)}
    else:
        result = flatpak_readiness(engine, target, binary, query)
    if path is not None and optional_fingerprint(path) != before:
        raise CompatError('진단 중 APK 파일이 변경되었습니다.')
    if optional_fingerprint(binary) != identity:
        return dict(report, status='command-changed')
    if _query_clock() >= deadline:
        return dict(report, status='timeout')
    return dict(report, **result)
