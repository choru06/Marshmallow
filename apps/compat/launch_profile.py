# SPDX-License-Identifier: MIT
"""Explicit per-app arguments, working directory and existing Python venv."""
from dataclasses import dataclass, replace
import hashlib
import json
import os
from pathlib import Path
import unicodedata

from .core import CompatError, QEMU_ELF
from .identity import optional_fingerprint

# Only adapters whose selected program precedes the application's arguments.
SUPPORTED = frozenset({'native-elf', 'wine', 'java', 'dotnet', 'mono', 'python',
                       'node', 'ruby', 'perl', 'lua', 'tcl', 'r'}) | frozenset(QEMU_ELF)


def clean(value):
    return isinstance(value, str) and not any(unicodedata.category(c) in ('Cc', 'Cf', 'Cs') for c in value)


def absolute(value):
    return value is None or (clean(value) and 0 < len(value) <= 4096 and os.path.isabs(value))


@dataclass(frozen=True)
class LaunchProfile:
    args: tuple = ()
    cwd: str = None
    venv: str = None

    @classmethod
    def parse(cls, value):
        if (not isinstance(value, dict) or set(value) != {'args', 'cwd', 'venv'}
                or not isinstance(value['args'], list) or len(value['args']) > 32
                or any(not clean(arg) or len(arg) > 2048 for arg in value['args'])
                or sum(len(arg.encode('utf-8')) for arg in value['args']) > 8192
                or not absolute(value['cwd']) or not absolute(value['venv'])):
            raise CompatError('실행 인수 배열 또는 작업 디렉터리/가상환경 절대 경로를 확인해 주세요.')
        return cls(tuple(value['args']), value['cwd'], value['venv'])

    def public(self):
        return {'args': list(self.args), 'cwd': self.cwd, 'venv': self.venv}


def parse_profile_json(raw):
    if raw is None:
        return None
    if not isinstance(raw, str) or len(raw) > 32768:
        raise CompatError('실행 설정 JSON 크기를 확인해 주세요.')
    def unique(pairs):
        value = {}
        for key, item in pairs:
            if key in value:
                raise CompatError('실행 설정에 중복 항목이 있습니다.')
            value[key] = item
        return value
    try:
        value = json.loads(raw, object_pairs_hook=unique)
    except (ValueError, RecursionError) as exc:
        raise CompatError('실행 설정 JSON 형식을 확인해 주세요.') from exc
    return LaunchProfile.parse(value).public()


def directory(value):
    if not absolute(value) or value is None:
        raise CompatError('기존 디렉터리 절대 경로를 선택해 주세요.')
    fp = optional_fingerprint(value, directory=True)
    if fp is None or not absolute(fp[0]) or not os.access(fp[0], os.R_OK | os.X_OK):
        raise CompatError('읽고 접근할 수 있는 기존 디렉터리를 선택해 주세요.')
    return fp[0], fp


def venv_evidence(value):
    root, root_fp = directory(value)
    binary_dir, bin_fp = directory(str(Path(root) / 'bin'))
    if (root == '/' or binary_dir != str(Path(root) / 'bin')
            or any(fp[3] not in (0, os.getuid()) or fp[4] & 0o022 for fp in (root_fp, bin_fp))):
        raise CompatError('사용자 또는 root 소유의 비공유 Python 가상환경을 선택해 주세요.')
    config = str(Path(root) / 'pyvenv.cfg')
    python = str(Path(binary_dir) / 'python')
    cfg_fp, py_fp = optional_fingerprint(config), optional_fingerprint(python)
    if (cfg_fp is None or cfg_fp[0] != config or not 0 < cfg_fp[5] <= 65536
            or cfg_fp[3] not in (0, os.getuid()) or cfg_fp[4] & 0o022
            or not os.access(config, os.R_OK) or py_fp is None):
        raise CompatError('가상환경의 pyvenv.cfg 및 bin/python을 확인해 주세요.')
    # A normal venv symlinks its interpreter to a system Python. Preserve
    # the venv's original path, while binding the resolved executable inode.
    from .elf_launch import native_permission
    if py_fp[3] not in (0, os.getuid()) or py_fp[4] & 0o022:
        raise CompatError('신뢰하는 비공유 Python 인터프리터를 선택해 주세요.')
    native_permission(python, py_fp)
    return root, ((root, True, root_fp), (binary_dir, True, bin_fp),
                  (config, False, cfg_fp), (python, False, py_fp))


def capture(engine, profile):
    value = LaunchProfile.parse(profile.public())
    if value != LaunchProfile() and engine not in SUPPORTED:
        raise CompatError('이 엔진에는 사용자 실행 설정을 적용할 수 없습니다.')
    if value.venv is not None and engine != 'python':
        raise CompatError('Python 가상환경은 Python 엔진에만 지정할 수 있습니다.')
    rows = ()
    if value.cwd is not None:
        cwd, fp = directory(value.cwd)
        value = replace(value, cwd=cwd)
        rows += ((cwd, True, fp),)
    if value.venv is not None:
        root, evidence = venv_evidence(value.venv)
        value = replace(value, venv=root)
        rows += evidence
    return value, rows


def profile_digest(rows):
    return hashlib.sha256(json.dumps(rows, ensure_ascii=True, separators=(',', ':')).encode('ascii')).hexdigest()


def profile_from_plan(plan):
    return LaunchProfile(plan.arguments, plan.cwd, plan.python_venv)


def profile_record(plan):
    value, evidence = capture(plan.engine, profile_from_plan(plan))
    if any(row not in plan.identities for row in evidence):
        raise CompatError('실행 설정의 파일 또는 환경이 변경되었습니다.')
    return value.public(), profile_digest(evidence)


def profiled_plan(planner, engine, target, prefix, *, sysroot=None, profile=None):
    value, rows = capture(engine, LaunchProfile.parse(profile) if profile is not None else LaunchProfile())
    kwargs = {}
    if sysroot is not None:
        kwargs['sysroot'] = sysroot
    if value.venv is not None:
        kwargs['python_venv'] = value.venv
    plan = planner(engine, target, prefix, **kwargs)
    if value == LaunchProfile():
        return plan
    if plan.operation != 'launch' or plan.engine != engine:
        raise CompatError('명시적인 앱 실행에만 사용자 설정을 적용할 수 있습니다.')
    plan = replace(plan, arguments=value.args, cwd=value.cwd,
                   identities=plan.identities + tuple(row for row in rows if row not in plan.identities))
    from .core import validate_plan_identity
    validate_plan_identity(plan)
    return plan
