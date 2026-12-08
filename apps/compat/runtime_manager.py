# SPDX-License-Identifier: MIT
"""Explicit package metadata queries and reviewed distribution install plans."""
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys

from .core import CompatError

PACKAGE_NAME = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9.+_-]{0,127}')
VERSION = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9.+:~_-]{0,191}')
ARCH = re.compile(r'[a-zA-Z0-9_]{1,40}')
TOOLS = {'sudo', 'apt-get', 'dnf', 'dpkg-query', 'rpm', 'pacman'}
INSTALLERS = {'apt': ('apt-get', '--no-remove', '-o', 'APT::Get::Assume-Yes=false', 'install'),
              'dnf': ('dnf', '--setopt=assumeyes=False', 'install')}
QUERIES = {'apt': ('dpkg-query', '-W', '-f=${db:Status-Abbrev}\t${Version}\t${Architecture}\n'),
           'dnf': ('rpm', '-q', '--qf', '%{EPOCHNUM}:%{VERSION}-%{RELEASE}\t%{ARCH}\n'),
           'pacman': ('pacman', '-Q', '--')}


def system_tool(name):
    """Never invoke a user PATH entry for package management."""
    if name not in TOOLS:
        return None
    path = Path('/usr/bin') / name
    try:
        actual = path.resolve(strict=True)
        if actual.parent != Path('/usr/bin'):
            return None
        for parent in actual.parents:
            info = parent.stat()
            if info.st_uid != 0 or info.st_mode & 0o022:
                return None
        info = actual.stat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022
                or not os.access(path, os.X_OK)):
            return None
        return {'path': str(path), 'identity': [str(actual), info.st_dev, info.st_ino, info.st_uid,
                info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns]}
    except (OSError, RuntimeError):
        return None


def select_rows(report, engines):
    if (not isinstance(engines, (list, tuple)) or not 0 < len(engines) <= 64
            or any(not isinstance(x, str) or not PACKAGE_NAME.fullmatch(x) for x in engines)):
        raise CompatError('지원하는 런타임 ID를 선택해 주세요.')
    rows = {row['engine']: row for row in report['engines']}
    selected = []
    for engine in sorted(set(engines)):
        if engine not in rows:
            raise CompatError('지원하는 런타임 ID를 선택해 주세요.')
        row = rows[engine]
        package = row.get('package', '')
        if not isinstance(package, str) or (package and not PACKAGE_NAME.fullmatch(package)):
            raise CompatError('패키지 매핑을 확인해 주세요.')
        selected.append(row)
    return selected


def build_install_plan(report, engines, *, resolve=system_tool):
    rows = select_rows(report, engines)
    engines = [row['engine'] for row in rows]
    packages, skipped, blocked = set(), [], []
    manager = report['package_manager']
    for row in rows:
        if row['status'] == 'command-found':
            skipped.append(row['engine'])
        elif (row['status'] == 'command-missing' and row.get('package') and row.get('install_argv')
              and report['package_guidance'] == 'curated-hints'):
            packages.add(row['package'])
        else:
            blocked.append(row['engine'])
    tools, argv = {}, []
    packages = sorted(packages)
    if packages and not blocked and manager in INSTALLERS:
        name, *options = INSTALLERS[manager]
        tools = {key: resolve(key) for key in ('sudo', name)}
        if all(tools.values()):
            argv = [tools['sudo']['path'], '--', tools[name]['path'], *options, *packages]
    evidence = {'engines': engines, 'packages': packages, 'skipped': skipped, 'blocked': blocked,
                'distribution': report['distribution'], 'architecture': report['architecture'],
                'package_manager': manager, 'argv': argv, 'tools': tools,
                'command_statuses': {row['engine']: row['status'] for row in rows}}
    digest = hashlib.sha256(json.dumps(evidence, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    apply_command = shlex.join(['python3', '-B', '-m', 'apps.compat', 'runtime', 'apply',
                                *engines, '--digest', digest]) if argv else ''
    return {**evidence, 'digest': digest, 'can_apply': bool(argv), 'apply_command': apply_command,
            'verification': 'package-plan-only',
            'warning': '설치 후보이며 저장소 가용성·의존성 해결은 미검증입니다. 패키지 관리자가 다른 의존성을 변경할 수 있습니다. Arch 및 수동 준비 환경은 직접 확인하세요.'}


def apply_install(engines, digest, *, reporter=None, resolve=system_tool, runner=None, terminal=None):
    if os.geteuid() == 0:
        raise CompatError('root에서 실행하지 마세요. 일반 사용자 터미널에서 승인하세요.')
    if terminal is None:
        terminal = all(stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr))
    if not terminal:
        raise CompatError('대화형 터미널에서만 설치를 승인할 수 있습니다.')
    if reporter is None:
        from .setup import setup_report
        reporter = setup_report
    plan = build_install_plan(reporter(), engines, resolve=resolve)
    if (not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest)
            or not plan['can_apply'] or not hmac.compare_digest(plan['digest'], digest)
            or any(resolve(key) != value for key, value in plan['tools'].items())):
        raise CompatError('설치 계획 또는 시스템 도구가 변경됐습니다. 다시 계획을 확인하세요.')
    env = {'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LANG': 'C', 'LC_ALL': 'C'}
    if re.fullmatch(r'[A-Za-z0-9_+.-]{1,80}', os.environ.get('TERM', '')):
        env['TERM'] = os.environ['TERM']
    try:
        result = (runner or subprocess.run)(plan['argv'], env=env, shell=False, check=False)
    except OSError as exc:
        raise CompatError('패키지 관리자 실행에 실패했습니다. 설치 상태를 다시 확인하세요.') from exc
    return result.returncode


def package_version(report, engine, *, resolve=system_tool, runner=None):
    row = select_rows(report, [engine])[0]
    package = row.get('package', '')
    result = {'engine': engine, 'package': package, 'versions': [], 'verification': 'package-metadata-only'}
    query = QUERIES.get(report['package_manager'])
    if not package or not query:
        return dict(result, status='no-package-mapping')
    tool = resolve(query[0])
    if not tool:
        return dict(result, status='query-command-missing')
    if runner is None:
        from .inventory import bounded_query
        runner = bounded_query
    status, raw = runner((tool['path'], *query[1:], package), timeout=4, limit=16384,
                         env={'PATH': '/usr/bin:/bin'})
    if status != 'ok':
        return dict(result, status=status)
    versions = set()
    for line in raw.splitlines():
        fields = line.split('\t')
        if query[0] == 'dpkg-query':
            if len(fields) != 3 or len(fields[0]) != 3 or fields[0][1:] != 'i ':
                continue
            version, arch = fields[1:]
        elif query[0] == 'rpm':
            if len(fields) != 2:
                continue
            version, arch = fields
        else:
            fields = line.split(' ')
            if len(fields) != 2 or fields[0] != package:
                continue
            version, arch = fields[1], ''
        if VERSION.fullmatch(version) and (not arch or ARCH.fullmatch(arch)):
            versions.add((version, arch))
    return dict(result, status='reported-installed' if versions else 'not-reported',
                versions=[{'version': v, 'architecture': a} for v, a in sorted(versions)])
