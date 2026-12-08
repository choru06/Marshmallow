# SPDX-License-Identifier: MIT
"""Reviewed Winetricks transactions for private system-Wine prefixes."""
import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import stat
import subprocess
import sys

from .core import CompatError

# Order is deliberate; never accept arbitrary verbs, flags, or local scripts.
VERBS = {
    'vcrun2005': 'Visual C++ 2005', 'vcrun2008': 'Visual C++ 2008',
    'vcrun2010': 'Visual C++ 2010', 'vcrun2012': 'Visual C++ 2012',
    'vcrun2013': 'Visual C++ 2013', 'vcrun2022': 'Visual C++ 2015–2022',
    'd3dx9': 'DirectX 9 D3DX', 'd3dcompiler_47': 'D3DCompiler 47',
    'xinput': 'XInput', 'corefonts': 'Microsoft Core Fonts',
    'dxvk': 'DXVK (version supplied by Winetricks)',
    'vkd3d': 'VKD3D (version supplied by Winetricks)',
    'dotnet48': '.NET Framework 4.8 (manual selection only)',
}
NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}')
MAX_LOG = 65536
SYSTEM_PATH = '/usr/bin:/bin'


def candidates(details):
    """Direct import hints only; never infer an exact .NET version or install."""
    if details.get('kind') != 'pe' or details.get('status') != 'parsed':
        return []
    matches = {}
    for name in details.get('libraries', []):
        if not isinstance(name, str):
            continue
        verb = None
        match = re.fullmatch(r'(?:msvcp|msvcr|vcruntime|concrt|mfc|vcomp)(80|90|100|110|120|140)(?:_[0-9]+|u)?\.dll', name)
        if match:
            verb = dict(zip(('80','90','100','110','120','140'), tuple(VERBS)[:6]))[match[1]]
        elif re.fullmatch(r'd3dx9_[0-9]+\.dll', name):
            verb = 'd3dx9'
        elif name == 'd3dcompiler_47.dll':
            verb = 'd3dcompiler_47'
        elif name in ('xinput1_3.dll',):
            verb = 'xinput'
        elif name in ('d3d8.dll','d3d9.dll','d3d10.dll','d3d10_1.dll','d3d10core.dll','d3d11.dll','dxgi.dll'):
            verb = 'dxvk'
        elif name in ('d3d12.dll','d3d12core.dll'):
            verb = 'vkd3d'
        if verb:
            matches.setdefault(verb, set()).add(name)
    return [{'verb': v, 'label': VERBS[v], 'imports': sorted(matches[v]), 'verification': 'import-hint-only'}
            for v in VERBS if v in matches]


def stamp(info):
    return [info.st_dev, info.st_ino, info.st_uid, info.st_mode, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns]


def read_log(fd):
    result = {'recorded': [], 'verification': 'winetricks-log-only', 'sha256': None}
    try:
        child = os.open('winetricks.log', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=fd)
    except FileNotFoundError:
        return dict(result, status='absent')
    except OSError:
        return dict(result, status='unavailable')
    try:
        with os.fdopen(child, 'rb') as stream:
            before = os.fstat(stream.fileno())
            if (not stat.S_ISREG(before.st_mode) or before.st_uid != os.getuid() or before.st_size > MAX_LOG):
                return dict(result, status='unavailable')
            raw = stream.read(MAX_LOG + 1)
            if (len(raw) > MAX_LOG or stamp(os.fstat(stream.fileno())) != stamp(before)
                    or stamp(os.stat('winetricks.log', dir_fd=fd, follow_symlinks=False)) != stamp(before)):
                return dict(result, status='unavailable')
        recorded = sorted(set(raw.decode('utf-8').splitlines()) & VERBS.keys())
        return dict(result, status='reported', recorded=recorded, sha256=hashlib.sha256(raw).hexdigest())
    except (OSError, UnicodeError):
        return dict(result, status='unavailable')


def resolve_tool(name):
    if name not in ('wine', 'wineserver', 'winetricks'):
        return None
    path = shutil.which(name, path=SYSTEM_PATH)
    if not path:
        return None
    try:
        actual = Path(path).resolve(strict=True)
        info = actual.stat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o6022
                or not os.access(actual, os.X_OK)):
            return None
        for parent in actual.parents:
            meta = parent.stat()
            if meta.st_uid != 0 or meta.st_mode & 0o022:
                return None
        return {'path': path, 'identity': [str(actual), *stamp(info)]}
    except (OSError, RuntimeError):
        return None


def session_env(plan):
    allowed = ('HOME','USER','LOGNAME','DISPLAY','WAYLAND_DISPLAY','XAUTHORITY','XDG_RUNTIME_DIR',
               'DBUS_SESSION_BUS_ADDRESS','LANG','LC_ALL','TERM')
    env = {key: os.environ[key] for key in allowed if key in os.environ}
    env.update(PATH=SYSTEM_PATH, WINEPREFIX=plan['prefix_path'], WINE=plan['tools']['wine']['path'],
               WINESERVER=plan['tools']['wineserver']['path'])
    return env


class ComponentManager:
    def __init__(self, prefixes=None, backup=None, *, resolve=resolve_tool, binding=None, state=None,
                 wait=None, terminal=None, tree_snapshot=None):
        if prefixes is None or binding is None or state is None:
            from .prefixes import PrefixManager, prefix_state
            from .engines import read_binding
            prefixes = PrefixManager() if prefixes is None else prefixes
            binding = read_binding if binding is None else binding
            state = prefix_state if state is None else state
        self.prefixes, self.backup = prefixes, backup
        self.resolve, self.binding, self.state = resolve, binding, state
        if wait is None:
            from .inventory import bounded_query
            wait = bounded_query
        self.wait = wait
        self.tree_snapshot = tree_snapshot
        self.terminal = terminal or (lambda: all(stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr)))

    @contextmanager
    def locked(self, name):
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise CompatError('관리형 Wine 환경 이름을 확인해 주세요.')
        with self.prefixes.open_root() as root:
            if root is None:
                raise CompatError('Wine 관리 환경이 없습니다.')
            with self.prefixes.open_prefix(root, name) as fd:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError as exc:
                    raise CompatError('Wine 환경이 사용 중입니다.') from exc
                path = self.prefixes.checked_path(root, fd, name)
                if self.state(fd) != 'layout-present' or self.binding(root, self.prefixes.root, name, path, fd) is not None:
                    raise CompatError('초기화된 시스템 Wine 관리 환경만 지원합니다. 연결 번들은 지원하지 않습니다.')
                yield root, fd, path

    def snapshot(self, name, backup, verbs, fd, path):
        if not isinstance(backup, str) or not NAME.fullmatch(backup):
            raise CompatError('새 백업 이름을 확인해 주세요.')
        if (not isinstance(verbs, (list, tuple)) or not 0 < len(verbs) <= 32
                or any(not isinstance(v, str) or v not in VERBS for v in verbs)):
            raise CompatError('지원하는 구성요소를 선택해 주세요.')
        verbs = [v for v in VERBS if v in verbs]
        if 'dotnet48' in verbs and len(verbs) != 1:
            raise CompatError('.NET Framework는 별도의 설치 계획으로 검토해 주세요.')
        tools = {name: self.resolve(name) for name in ('wine','wineserver','winetricks')}
        if not all(tools.values()):
            raise CompatError('신뢰하는 시스템 Wine 및 Winetricks 패키지를 설치해 주세요.')
        log = read_log(fd)
        if log['status'] == 'unavailable':
            raise CompatError('Winetricks 기록을 안전하게 읽을 수 없습니다.')
        evidence = {'prefix': name, 'prefix_path': path, 'backup': backup, 'verbs': verbs,
                    'tools': tools, 'log': log, 'prefix_stamp': stamp(os.fstat(fd)), 'markers': {}}
        for marker in ('system.reg','user.reg','drive_c'):
            info = os.stat(marker, dir_fd=fd, follow_symlinks=False)
            if (info.st_uid != os.getuid() or not (stat.S_ISDIR(info.st_mode) if marker == 'drive_c' else stat.S_ISREG(info.st_mode))):
                raise CompatError('Wine 환경 구조가 바뀌었습니다.')
            evidence['markers'][marker] = stamp(info)
        evidence['argv'] = [tools['winetricks']['path'], '--no-isolate', '--optout', *verbs]
        digest = hashlib.sha256(json.dumps(evidence, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        command = shlex.join(['python3','-B','-m','apps.compat','components','apply',name,backup,*verbs,
                              '--digest',digest,'--confirm-offline'])
        return dict(evidence, digest=digest, apply_command=command, verification='plan-only',
                    warning='새 백업을 먼저 생성합니다. 외부 실행을 종료하고, 다운로드·라이선스·의존성·그래픽 충돌을 직접 검토하세요.')

    def plan(self, name, backup, verbs):
        with self.locked(name) as (_, fd, path):
            return self.snapshot(name, backup, verbs, fd, path)

    def status(self, name):
        with self.locked(name) as (_, fd, path):
            return {'prefix': name, 'prefix_path': path, 'log': read_log(fd),
                    'components': [{'verb': v, 'label': label} for v,label in VERBS.items()],
                    'tools_present': {v: self.resolve(v) is not None for v in ('wine','wineserver','winetricks')},
                    'verification': 'metadata-only'}

    def apply(self, name, backup, verbs, digest, *, offline=False, runner=None):
        if os.geteuid() == 0 or offline is not True or not self.terminal():
            raise CompatError('모든 Wine 앱을 종료하고 일반 사용자 대화형 터미널에서 --confirm-offline으로 확인하세요.')
        if not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
            raise CompatError('검토한 설치 계획 digest가 필요합니다.')
        def check(fd, path):
            plan = self.snapshot(name, backup, verbs, fd, path)
            if not hmac.compare_digest(plan['digest'], digest):
                raise CompatError('설치 계획이 변경되었습니다. 다시 검토해 주세요.')
            status, _ = self.wait((plan['tools']['wineserver']['path'], '--wait'), timeout=4, env=session_env(plan))
            if status != 'ok':
                raise CompatError('Wine 서버 종료를 확인하지 못했습니다.')
            if self.snapshot(name, backup, verbs, fd, path) != plan:
                raise CompatError('Wine 서버 대기 중 환경이 변경되었습니다.')
            return plan
        tree_snapshot = self.tree_snapshot
        if tree_snapshot is None:
            from .backup import scan_tree
            tree_snapshot = scan_tree
        with self.locked(name) as (_, fd, path):
            check(fd, path)
            before_tree = tree_snapshot(fd)
        # Existing backup manager takes its own exclusive lock. It verifies a
        # stable read, not an atomic snapshot. Never claim external quiescence.
        manager = self.backup
        if manager is None:
            from .backup import BackupManager
            manager = BackupManager(prefixes=self.prefixes)
        manager.create(name, backup, offline=True)
        manager.verify(backup)
        with self.locked(name) as (root, fd, path):
            plan = check(fd, path)
            if tree_snapshot(fd) != before_tree:
                raise CompatError('백업 전후 Wine 환경의 파일 구조가 변경되었습니다. 새 계획을 검토해 주세요.')
            if self.snapshot(name, backup, verbs, fd, path) != plan:
                raise CompatError('검증 중 Wine 환경이 변경되었습니다.')
            if self.prefixes.checked_path(root, fd, name) != path:
                raise CompatError('Wine 환경 경로가 변경되었습니다.')
            result = (runner or subprocess.run)(plan['argv'], shell=False, check=False, env=session_env(plan))
            log = read_log(fd)
        return {'prefix': name, 'backup': backup, 'returncode': result.returncode,
                'log': log, 'compatibility_verified': False, 'verification': 'invocation-returned',
                'warning': '백업은 보존됩니다. 설치 성공·실제 DLL 적용·앱 호환성은 별도 확인 대상입니다.'}


def main(argv=None):
    parser = argparse.ArgumentParser(description='Mallow Compat reviewed Windows components')
    sub = parser.add_subparsers(dest='action', required=True)
    sub.add_parser('status').add_argument('prefix')
    for action in ('plan','apply'):
        cmd = sub.add_parser(action)
        cmd.add_argument('prefix')
        cmd.add_argument('backup')
        cmd.add_argument('verbs', nargs='+', choices=VERBS)
        if action == 'apply':
            cmd.add_argument('--digest', required=True)
            cmd.add_argument('--confirm-offline', action='store_true', required=True)
    args = parser.parse_args(argv)
    try:
        manager = ComponentManager()
        if args.action == 'status':
            result = manager.status(args.prefix)
        elif args.action == 'plan':
            result = manager.plan(args.prefix, args.backup, args.verbs)
        else:
            result = manager.apply(args.prefix, args.backup, args.verbs, args.digest, offline=args.confirm_offline)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        code = result.get('returncode', 0)
        return code if code >= 0 else 128 - code
    except (CompatError, OSError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == '__main__':
    raise SystemExit(main())
