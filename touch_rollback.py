# SPDX-License-Identifier: MIT
"""Offline standalone bundle checkpoint and rollback using the existing installer."""
import hashlib
import hmac
import json
import os
import re
import shutil
import stat
import tempfile

MAX_MANIFEST = 16 * 1024 * 1024
FORMAT = 'marshmallow-standalone-checkpoint-1'


def target(layout):
    return layout.base / ('.' + layout.bundle.name + '.rollback-checkpoint')


def _check(api, layout):
    if not layout.standalone or os.getuid() == 0 or os.getuid() != os.geteuid():
        raise ValueError('독립 셸을 설치한 일반 사용자로 실행하세요.')
    api.check_parent(layout.receipt)


def _no_journal(api, layout):
    if api.present(layout.journal):
        raise ValueError('중단 작업을 먼저 recover로 확인하세요.')


def _current(api, layout):
    units, raw = api.load_receipt(layout)
    if not units or not api.present(layout.bundle):
        raise ValueError('검증 가능한 현재 설치본이 필요합니다.')
    return units, raw


def _manifest_bytes(record):
    return (json.dumps(record, sort_keys=True, ensure_ascii=True) + '\n').encode('ascii')


def _read_checkpoint(api, layout, *, path=None):
    path = target(layout) if path is None else path
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError('안전하지 않은 체크포인트 폴더입니다.')
    if {p.name for p in path.iterdir()} != {'bundle', 'manifest.json'}:
        raise ValueError('체크포인트 파일 구성이 다릅니다.')
    fd = os.open(path / 'manifest.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or info.st_size > MAX_MANIFEST):
            raise ValueError('안전하지 않은 체크포인트 기록입니다.')
        raw = stream.read(MAX_MANIFEST + 1)
    if not 0 < len(raw) <= MAX_MANIFEST:
        raise ValueError('체크포인트 기록 크기가 올바르지 않습니다.')
    record = json.loads(raw)
    if (not isinstance(record, dict) or set(record) != {'format', 'version', 'config', 'bundle'}
            or record['format'] != FORMAT or record['version'] != api.VERSION
            or record['config'] != str(layout.config) or not api.valid_item(record['bundle'])):
        raise ValueError('이 설치와 호환되지 않는 체크포인트입니다.')
    bundle = path / 'bundle'
    actual = api.recorded(api.signature(bundle))
    if actual != record['bundle'] or api.source_item(bundle) != actual:
        raise ValueError('체크포인트 내용 또는 권한이 변경됐습니다.')
    return bundle, actual, raw


def diagnose(api, layout):
    _check(api, layout)
    result = {'schemaVersion': 1, 'journal': 'none', 'installation': 'unverified',
              'checkpoint': 'unverified', 'optionalDriftCount': None, 'next': 'none'}
    if api.present(layout.journal):
        try:
            record = api.recover(layout, apply=False)
            result['journal'] = 'cleanup' if record['committed'] else 'interrupted'
            result['next'] = 'recover'
        except (OSError, ValueError, RecursionError):
            result['journal'] = 'invalid'
            result['next'] = 'inspect'
        return result
    result['checkpoint'] = 'absent'
    current = None
    try:
        units, _ = api.load_receipt(layout)
        if units and api.present(layout.bundle):
            current = api.recorded(units['bundle'])
            result['installation'] = 'verified'
            result['optionalDriftCount'] = len(api.receipt_drift(layout, units))
        elif not units and not api.present(layout.bundle):
            result['installation'] = 'absent'
        else:
            result['installation'] = 'invalid'
    except (OSError, ValueError, RecursionError):
        result['installation'] = 'invalid'
    if api.present(target(layout)):
        try:
            _, item, _ = _read_checkpoint(api, layout)
            result['checkpoint'] = 'identical' if item == current else 'verified'
        except (OSError, ValueError, RecursionError):
            result['checkpoint'] = 'invalid'
    if result['installation'] == 'invalid' or result['checkpoint'] == 'invalid':
        result['next'] = 'inspect'
    elif result['installation'] == 'verified':
        if result['checkpoint'] == 'verified':
            result['next'] = 'rollback-preview'
        elif result['checkpoint'] == 'absent':
            result['next'] = 'checkpoint'
    return result


def checkpoint(api, layout, *, apply=False, replace=False):
    """Keep one verified copy of the installed bundle.

    Without ``replace`` an existing checkpoint is never touched. With it, only
    a checkpoint that still verifies is swapped out, and only after the new
    copy is staged and verified: renameat2(RENAME_EXCHANGE) publishes the new
    copy and retires the old one in one step, so the slot always holds one
    complete checkpoint, and a failed check swaps the old one back."""
    _check(api, layout)
    _no_journal(api, layout)
    units, receipt = _current(api, layout)
    path = target(layout)
    item = api.recorded(units['bundle'])
    previous = None
    if api.present(path):
        if not replace:
            raise ValueError('기존 체크포인트를 별도 보관한 뒤 다시 실행하세요.')
        try:
            _, existing, _ = _read_checkpoint(api, layout)
        except (OSError, ValueError, RecursionError) as error:
            raise ValueError('기존 체크포인트를 검증할 수 없어 교체하지 않습니다. '
                             '다른 위치에 보관한 뒤 다시 실행하세요. ' + str(error)) from None
        if existing == item:
            return {'state': 'unchanged'}
        previous = path.lstat()
    if not apply:
        return {'state': 'ready', 'replace': True} if previous else {'state': 'ready'}
    api.check_shell_stopped(layout, {'bundle'})
    from pathlib import Path
    stage = Path(tempfile.mkdtemp(prefix='.rollback-stage-', dir=layout.base))
    stage_fd = os.open(stage, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    staged = os.fstat(stage_fd)
    published = False

    def owned(candidate, info=staged):
        try:
            return os.path.samestat(candidate.lstat(), info)
        except FileNotFoundError:
            return False

    def verify(candidate):
        if not owned(candidate):
            raise ValueError('체크포인트 폴더가 변경됐습니다.')
        _, actual, manifest = _read_checkpoint(api, layout, path=candidate)
        if actual != item or manifest != raw or not owned(candidate):
            raise ValueError('체크포인트 내용이 변경됐습니다.')

    try:
        shutil.copytree(layout.bundle, stage / 'bundle', symlinks=True)
        if api.recorded(api.signature(stage / 'bundle')) != item or api.source_item(stage / 'bundle') != item:
            raise ValueError('복사한 설치본이 기록과 일치하지 않습니다.')
        raw = _manifest_bytes({'format': FORMAT, 'version': api.VERSION,
                               'config': str(layout.config), 'bundle': item})
        if len(raw) > MAX_MANIFEST:
            raise ValueError('체크포인트 기록 크기 한도를 초과했습니다.')
        fd = os.open(stage / 'manifest.json', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        api.flush_stores(layout, set())
        if _current(api, layout)[1] != receipt or api.recorded(api.signature(layout.bundle)) != item:
            raise ValueError('보관 중 설치본이 바뀌었습니다.')
        _no_journal(api, layout)
        verify(stage)
        if previous is None:
            api.move_new(stage, path)
            published = True
            api.sync_directory(layout.base)
            verify(path)
            return {'state': 'created'}
        # The old checkpoint must still be the one verified above.
        if not owned(path, previous):
            raise ValueError('기존 체크포인트가 변경됐습니다.')
        try:
            _read_checkpoint(api, layout)
        except (OSError, ValueError, RecursionError) as error:
            raise ValueError('기존 체크포인트가 변경됐습니다. ' + str(error)) from None
        try:
            api.exchange(stage, path)
        except OSError as error:
            raise ValueError('이 파일 시스템에서는 체크포인트를 안전하게 교체할 수 없습니다. '
                             '기존 체크포인트를 다른 위치에 보관한 뒤 다시 실행하세요. ' + str(error)) from None
        # The stage name now holds the retired checkpoint.
        published = True
        api.sync_directory(layout.base)
        try:
            verify(path)
        except (OSError, ValueError, RecursionError):
            if owned(path) and owned(stage, previous):
                api.exchange(stage, path)
                api.sync_directory(layout.base)
                published = False  # The stage name holds the rejected copy again.
            raise
        if owned(stage, previous):
            shutil.rmtree(stage)
        return {'state': 'replaced'}
    finally:
        try:
            if not published and owned(stage):
                shutil.rmtree(stage)
        finally:
            os.close(stage_fd)


def rollback(api, layout, *, apply=False, token=None):
    _check(api, layout)
    _no_journal(api, layout)
    api.require_distribution(layout)
    units, receipt = _current(api, layout)
    source, item, manifest = _read_checkpoint(api, layout)
    if api.recorded(units['bundle']) == item:
        return {'state': 'unchanged'}
    expected = hashlib.sha256(hashlib.sha256(receipt).digest() + hashlib.sha256(manifest).digest()).hexdigest()
    if not apply:
        return {'state': 'ready', 'token': expected}
    if not isinstance(token, str) or not re.fullmatch(r'[0-9a-f]{64}', token) or not hmac.compare_digest(token, expected):
        raise ValueError('롤백 미리보기가 바뀌었습니다. 다시 확인하세요.')
    api.check_shell_stopped(layout, {'bundle'})
    # The installed receipt and checkpoint remain authoritative. Reuse the
    # existing journal/transaction machinery, not a separate rename protocol.
    api.transact(layout, {'bundle': (source, item)}, ['bundle'], units, receipt)
    return {'state': 'restored'}
