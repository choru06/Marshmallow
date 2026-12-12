# SPDX-License-Identifier: MIT
"""Offline, non-overwriting VM backup/recovery of media and configuration.

A manifest is the last publication step, not an authenticity signature.
No live RAM, guest-consistency guarantee, or automatic guest launch.
"""
from contextlib import ExitStack, contextmanager
import ctypes
from dataclasses import asdict, replace
import errno
import fcntl
import json
import os
from pathlib import Path
import stat
import time

from .catalog import strict_object
from .core import CompatError
from .identity import file_stamp, optional_fingerprint
from .firmware import flash_fd
from .tpm import state_fd, snapshot, state_path, STATE_FILES
from .vm import VMRequest, media_fd, signature, disk_format, copy_pinned_disk
from .vm_profiles import VMProfiles, profile_name

MANIFEST = "manifest.json"
MANIFEST_TEMP = ".manifest.tmp"
MAX_MANIFEST = 65536
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
READ_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
WRITE_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
FIELDS = ("disk", "iso", "firmware_code", "firmware_vars", "tpm_state")


def require_offline(offline):
    if os.geteuid() == 0 or offline is not True:
        raise CompatError("일반 사용자 계정에서 관련 VM을 모두 종료한 후 명시적으로 확인해 주세요.")


def directory_identity(fd, path):
    info = os.fstat(fd)
    result = (str(path), info.st_dev, info.st_ino, info.st_uid, info.st_mode)
    if (info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700
            or optional_fingerprint(path, directory=True) != result):
        raise CompatError("현재 사용자 소유의 정규 0700 백업 폴더가 필요합니다.")
    return result


@contextmanager
def new_directory(value):
    path = state_path(value)
    parent = fd = None
    try:
        if path.parent.resolve(strict=True) != path.parent:
            raise CompatError("정규 부모 폴더를 선택해 주세요.")
        parent = os.open(path.parent, DIR_FLAGS)
        info = os.fstat(parent)
        if optional_fingerprint(path.parent, directory=True) != (
                str(path.parent), info.st_dev, info.st_ino, info.st_uid, info.st_mode):
            raise CompatError("대상 부모 폴더가 변경되었습니다.")
        os.mkdir(path.name, 0o700, dir_fd=parent)
        fd = os.open(path.name, DIR_FLAGS, dir_fd=parent)
        directory_identity(fd, path)
        os.fsync(parent)
        yield path, fd
    except (OSError, RuntimeError) as exc:
        raise CompatError("새 백업/복구 폴더 작업에 실패했습니다. 기존 폴더는 덮어쓰지 않으며 미완료 파일은 남을 수 있습니다.") from exc
    finally:
        if fd is not None:
            os.close(fd)
        if parent is not None:
            os.close(parent)


def lock_exclusive(fd):
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        raise CompatError("VM 디스크, NVRAM 또는 TPM이 사용 중입니다.") from exc


def check_file(fd, identity):
    path = identity[0]
    if signature(Path(path), os.fstat(fd)) != identity or optional_fingerprint(path) != identity:
        raise CompatError("복사 중 원본 미디어가 변경되었습니다.")


@contextmanager
def locked_media(plan):
    """Acquire all cooperating guest locks in the same order as execute_vm."""
    req = plan.request
    with ExitStack() as stack:
        files, index = {}, 1
        for field, opener, writable in (
                ("disk", media_fd, True), ("iso", media_fd, False),
                ("firmware_code", flash_fd, False), ("firmware_vars", flash_fd, True)):
            value = getattr(req, field)
            if not value:
                continue
            fd, evidence = stack.enter_context(opener(value, writable, plan.identities[index]))
            index += 1
            if writable:
                lock_exclusive(fd)
            check_file(fd, evidence)
            files[field] = (fd, evidence)
        tpm = None
        if req.tpm_state:
            tpm = stack.enter_context(state_fd(req.tpm_state, plan.identities[-1], exclusive=True))
        def verify():
            for fd, identity in files.values():
                check_file(fd, identity)
            if tpm and snapshot(tpm[0], Path(req.tpm_state)) != tpm[1]:
                raise CompatError("복사 중 TPM 상태가 변경되었습니다.")
        verify()
        yield files, tpm, verify


def _copied_stamp(info):
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
        raise CompatError("복사된 미디어의 권한 또는 소유권이 변경되었습니다.")
    return file_stamp(info)


def _check_copied_files(directory, receipts):
    for name, receipt in receipts.items():
        if _copied_stamp(os.stat(name, dir_fd=directory, follow_symlinks=False)) != receipt:
            raise CompatError("복사된 미디어가 변경되었습니다.")


def _check_entries(directory, expected):
    found = set()
    with os.scandir(directory) as entries:
        for entry in entries:
            if entry.name not in expected:
                raise CompatError("백업/복구 폴더에 예상하지 못한 파일이 있습니다.")
            found.add(entry.name)
    if found != expected:
        raise CompatError("복사된 미디어가 누락되었습니다.")


def _tpm_identity(info):
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o700):
        raise CompatError("복사된 TPM 폴더의 권한 또는 소유권이 변경되었습니다.")
    return (info.st_dev, info.st_ino, info.st_uid, info.st_mode)


def _check_tpm(directory, receipt):
    identity, files = receipt
    child = os.open("tpm", DIR_FLAGS, dir_fd=directory)
    try:
        if _tpm_identity(os.fstat(child)) != identity:
            raise CompatError("복사된 TPM 폴더가 변경되었습니다.")
        _check_entries(child, set(files))
        _check_copied_files(child, files)
        if _tpm_identity(os.stat("tpm", dir_fd=directory, follow_symlinks=False)) != identity:
            raise CompatError("복사된 TPM 폴더가 변경되었습니다.")
    finally:
        os.close(child)


@contextmanager
def _watch_copies():
    """Catch writes within one timestamp tick without rescanning large ISOs."""
    events = -1
    add = None

    def watch(fd):
        nonlocal events, add
        # Disk-only conversions use their own publication receipt.
        if events < 0:
            libc = ctypes.CDLL(None)
            try:
                init, add = libc.inotify_init1, libc.inotify_add_watch
            except AttributeError as exc:
                raise CompatError("복사된 미디어의 변경 감시를 지원하지 않습니다.") from exc
            init.argtypes = (ctypes.c_int,)
            add.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32)
            events = init(os.O_NONBLOCK | os.O_CLOEXEC)
            if events < 0:
                raise CompatError("복사된 미디어의 변경 감시를 시작할 수 없습니다.")
        # IN_MODIFY on the pinned inode, after our own writes and before fsync.
        if add(events, os.fsencode(f"/proc/self/fd/{fd}"), 0x00000002) < 0:
            raise CompatError("복사된 미디어의 변경을 감시할 수 없습니다.")

    def check():
        if events < 0:
            return
        try:
            os.read(events, 4096)
        except BlockingIOError:
            return
        # Any event, including a lost watch or queue overflow, invalidates
        # the copy. Never consume a change and then accept the file.
        raise CompatError("복사된 미디어가 변경되었거나 감시가 중단되었습니다.")

    try:
        yield watch, check
    finally:
        if events >= 0:
            os.close(events)


def copy_bytes(fd, size, directory, name, deadline, *, watch=None):
    """Copy pinned media without materializing sparse holes or overwriting."""
    out = os.open(name, WRITE_FLAGS, 0o600, dir_fd=directory)
    with os.fdopen(out, "wb") as stream:
        os.fchmod(stream.fileno(), 0o600)
        offset = 0
        sparse = True
        unsupported = (errno.EINVAL, errno.ENOTSUP, errno.ENOSYS)
        while offset < size:
            if time.monotonic() >= deadline:
                raise CompatError("미디어 복사 시간 제한을 초과했습니다.")
            end = size
            if sparse:
                try:
                    data_start = os.lseek(fd, offset, os.SEEK_DATA)
                except OSError as exc:
                    if exc.errno == errno.ENXIO:
                        if os.fstat(fd).st_size != size:
                            raise CompatError("원본 미디어가 복사 중 변경되었습니다.") from exc
                        break
                    if exc.errno not in unsupported:
                        raise
                    sparse = False
                else:
                    if data_start >= size:
                        break
                    try:
                        end = min(size, os.lseek(fd, data_start, os.SEEK_HOLE))
                    except OSError as exc:
                        # SEEK_HOLE failure is not evidence that data is absent.
                        if exc.errno not in (*unsupported, errno.ENXIO):
                            raise
                        sparse = False
                        end = size
                    if data_start < offset or end <= data_start:
                        raise CompatError("원본 미디어 범위를 확인할 수 없습니다.")
                    offset = data_start
                    stream.seek(offset)
            while offset < end:
                if time.monotonic() >= deadline:
                    raise CompatError("미디어 복사 시간 제한을 초과했습니다.")
                data = os.pread(fd, min(1024**2, end - offset), offset)
                if not data:
                    raise CompatError("원본 미디어가 복사 중 짧아졌습니다.")
                stream.write(data)
                offset += len(data)
        if os.fstat(fd).st_size != size:
            raise CompatError("원본 미디어가 복사 중 변경되었습니다.")
        stream.truncate(size)
        stream.flush()
        if watch is not None:
            watch(stream.fileno())
        receipt = _copied_stamp(os.fstat(stream.fileno()))
        os.fsync(stream.fileno())
        if _copied_stamp(os.fstat(stream.fileno())) != receipt:
            raise CompatError("복사된 미디어가 변경되었습니다.")
        _check_copied_files(directory, {name: receipt})
        return receipt


def tpm_copy(tpm, directory, deadline, *, watch=None):
    os.mkdir("tpm", 0o700, dir_fd=directory)
    child = os.open("tpm", DIR_FLAGS, dir_fd=directory)
    try:
        identity = _tpm_identity(os.fstat(child))
        files = {}
        for entry in tpm[1][-1]:
            name = entry[0]
            # swtpm lock metadata is not persistent guest state.
            if name == ".lock":
                continue
            if name not in STATE_FILES:
                raise CompatError("알 수 없는 TPM 상태 파일입니다.")
            fd = os.open(name, READ_FLAGS, dir_fd=tpm[0])
            try:
                info = os.fstat(fd)
                current = (name, info.st_dev, info.st_ino, info.st_uid, info.st_mode,
                           info.st_size, info.st_mtime_ns, info.st_ctime_ns)
                if current != entry or not stat.S_ISREG(info.st_mode):
                    raise CompatError("TPM 상태 파일이 변경되었습니다.")
                files[name] = copy_bytes(fd, info.st_size, child, name, deadline, watch=watch)
                info = os.fstat(fd)
                if (name, info.st_dev, info.st_ino, info.st_uid, info.st_mode,
                        info.st_size, info.st_mtime_ns, info.st_ctime_ns) != entry:
                    raise CompatError("TPM 상태 파일이 복사 중 변경되었습니다.")
            finally:
                os.close(fd)
        os.fsync(child)
        receipt = (identity, files)
        _check_tpm(directory, receipt)
        return receipt
    finally:
        os.close(child)


def relative_request(req):
    return replace(req, disk="disk." + disk_format(req.disk) if req.disk else "",
                   iso="boot.iso" if req.iso else "",
                   firmware_code="code.fd" if req.firmware_code else "",
                   firmware_vars="vars.fd" if req.firmware_vars else "",
                   tpm_state="tpm" if req.tpm_state else "")


def absolute_request(req, path):
    return replace(req, **{field: str(path / getattr(req, field)) if getattr(req, field) else ""
                           for field in FIELDS})


def write_manifest(fd, req, *, before_publish=None):
    raw = json.dumps({"version": 1, "kind": "mallow-offline-vm",
                      "request": asdict(req)}, ensure_ascii=True).encode("utf-8")
    if len(raw) > MAX_MANIFEST:
        raise CompatError("백업 설정이 너무 큽니다.")
    # Atomic visibility of a complete manifest, never replace. Keep the
    # written inode pinned through publication, cleanup and directory sync.
    temporary = MANIFEST_TEMP
    # Read back the bounded manifest on the same inode: link/unlink change
    # ctime legitimately, which otherwise hides same-size, same-mtime edits.
    flags = (WRITE_FLAGS & ~os.O_WRONLY) | os.O_RDWR
    child = os.open(temporary, flags, 0o600, dir_fd=fd)
    try:
        os.fchmod(child, 0o600)
        with os.fdopen(child, "wb", closefd=False) as stream:
            stream.write(raw)
            stream.flush()
            written = _copied_stamp(os.fstat(child))
            os.fsync(child)
        if before_publish is not None:
            before_publish()
        current = os.fstat(child)
        if (current.st_nlink != 1 or file_stamp(current) != written
                or file_stamp(os.stat(temporary, dir_fd=fd, follow_symlinks=False)) != written):
            raise CompatError("백업 임시 manifest가 변경되었습니다.")
        os.link(f"/proc/self/fd/{child}", MANIFEST, dst_dir_fd=fd, follow_symlinks=True)
        linked = os.fstat(child)
        if (linked.st_nlink != 2 or file_stamp(linked)[:-1] != written[:-1]
                or os.pread(child, len(raw) + 1, 0) != raw
                or file_stamp(os.fstat(child)) != file_stamp(linked)
                or file_stamp(os.stat(temporary, dir_fd=fd, follow_symlinks=False)) != file_stamp(linked)):
            raise CompatError("공개 중 백업 manifest가 변경되었습니다.")
        os.unlink(temporary, dir_fd=fd)
        receipt = os.fstat(child)
        # The link and unlink change ctime and nlink, not file contents.
        if receipt.st_nlink != 1 or file_stamp(receipt)[:-1] != written[:-1]:
            raise CompatError("공개된 백업 manifest가 변경되었습니다.")
        os.fsync(fd)
        if (os.pread(child, len(raw) + 1, 0) != raw
                or _copied_stamp(os.fstat(child)) != file_stamp(receipt)
                or file_stamp(os.stat(MANIFEST, dir_fd=fd, follow_symlinks=False)) != file_stamp(receipt)):
            raise CompatError("공개된 백업 manifest가 변경되었습니다.")
    finally:
        # Preserve uncertain or incomplete files for recovery, never remove
        # a replacement path or a published completion marker on failure.
        os.close(child)


def read_backup(value):
    path = state_path(value)
    fd = None
    try:
        if path.resolve(strict=True) != path:
            raise CompatError("정규 백업 폴더를 선택해 주세요.")
        fd = os.open(path, DIR_FLAGS)
        directory_identity(fd, path)
        pin = os.open(MANIFEST, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
        try:
            info = os.fstat(pin)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600
                    or info.st_size > MAX_MANIFEST):
                raise CompatError("백업 manifest가 올바르지 않습니다.")
            with open(f"/proc/self/fd/{pin}", "rb") as stream:
                raw = stream.read(MAX_MANIFEST + 1)
                after = os.fstat(stream.fileno())
            if (len(raw) > MAX_MANIFEST or (info.st_size, info.st_mtime_ns, info.st_ctime_ns)
                    != (after.st_size, after.st_mtime_ns, after.st_ctime_ns)):
                raise CompatError("백업 manifest가 변경되었습니다.")
        finally:
            os.close(pin)
        data = json.loads(raw, object_pairs_hook=strict_object)
        if (not isinstance(data, dict) or set(data) != {"version", "kind", "request"}
                or type(data["version"]) is not int or data["version"] != 1
                or data["kind"] != "mallow-offline-vm" or not isinstance(data["request"], dict)
                or set(data["request"]) != set(VMRequest.__dataclass_fields__)):
            raise CompatError("지원하지 않는 백업 설정입니다.")
        req = VMRequest(**data["request"])
        for field, allowed in (("disk", ("", "disk.raw", "disk.qcow2")),
                               ("iso", ("", "boot.iso")), ("firmware_code", ("", "code.fd")),
                               ("firmware_vars", ("", "vars.fd")), ("tpm_state", ("", "tpm"))):
            if getattr(req, field) not in allowed:
                raise CompatError("백업 미디어의 상대 경로가 올바르지 않습니다.")
        expected = {MANIFEST} | {getattr(req, field) for field in FIELDS if getattr(req, field)}
        # Reject unknown top-level entries without materializing an unbounded directory.
        found = set()
        with os.scandir(fd) as entries:
            for entry in entries:
                if entry.name not in expected or entry.is_symlink():
                    raise CompatError("백업 폴더에 예상하지 못한 파일이 있습니다.")
                found.add(entry.name)
        if found != expected:
            raise CompatError("백업 구성 요소가 누락되었습니다.")
        directory_identity(fd, path)
        return absolute_request(req, path)
    except (OSError, ValueError, RuntimeError, TypeError, RecursionError) as exc:
        if isinstance(exc, CompatError):
            raise
        raise CompatError("완료된 백업 설정을 읽을 수 없습니다.") from exc
    finally:
        if fd is not None:
            os.close(fd)


def clone(plan, destination, *, manifest, check_source=None):
    req = plan.request
    target = state_path(destination)
    if req.tpm_state and target.is_relative_to(Path(req.tpm_state)):
        raise CompatError("TPM 상태 폴더 안에 백업/복구할 수 없습니다.")
    relative = relative_request(req)
    with locked_media(plan) as (files, tpm, verify):
        with new_directory(destination) as (path, directory), _watch_copies() as (watch, check_writes):
            receipts = {}
            if "disk" in files:
                fd, evidence = files["disk"]
                directory_identity(directory, path)
                copy_pinned_disk(req.disk, str(path / relative.disk), fd, evidence,
                                 on_published=lambda receipt: receipts.__setitem__(relative.disk, receipt))
            deadline = time.monotonic() + 300
            for field in ("iso", "firmware_code", "firmware_vars"):
                if field in files:
                    fd, evidence = files[field]
                    name = getattr(relative, field)
                    receipts[name] = copy_bytes(fd, evidence[5], directory, name, deadline, watch=watch)
            tpm_receipt = tpm_copy(tpm, directory, deadline, watch=watch) if tpm else None
            expected_files = {getattr(relative, field) for field in FIELDS
                              if field != "tpm_state" and getattr(relative, field)}
            if set(receipts) != expected_files or bool(tpm_receipt) != bool(relative.tpm_state):
                raise CompatError("복사된 미디어가 누락되었습니다.")
            expected = expected_files | ({"tpm"} if tpm_receipt else set())

            def verify_destination(extra=()):
                directory_identity(directory, path)
                _check_entries(directory, expected | set(extra))
                _check_copied_files(directory, receipts)
                if tpm_receipt:
                    _check_tpm(directory, tpm_receipt)
                directory_identity(directory, path)
                check_writes()

            verify()
            if check_source is not None:
                check_source()
            verify_destination()
            if manifest:
                # Manifest staging/sync is another opportunity to change media.
                write_manifest(directory, relative,
                               before_publish=lambda: verify_destination((MANIFEST_TEMP,)))
            else:
                os.fsync(directory)
            # The final sync can outlast each copied file's identity, not
            # just the containing directory. Never delete uncertain results.
            verify_destination((MANIFEST,) if manifest else ())
            return absolute_request(relative, path)


def backup_vm(profile_id, destination, *, offline, store=None):
    require_offline(offline)
    store = VMProfiles() if store is None else store
    plan = store.plan(profile_id)
    clone(plan, destination, manifest=True)
    return {"status": "backup-created", "path": destination, "memory_included": False,
            "warning": "게스트 메모리는 포함하지 않으며 파일 무결성 서명이 아닙니다."}


def restore_vm(source, destination, name, *, offline, store=None):
    require_offline(offline)
    name = profile_name(name)
    if state_path(destination).is_relative_to(state_path(source)):
        raise CompatError("백업 폴더 외부의 새 복구 경로를 선택해 주세요.")
    store = VMProfiles() if store is None else store
    request = read_backup(source)
    plan = store.planner(request)
    def check():
        if read_backup(source) != request:
            raise CompatError("백업 설정이 변경되었습니다.")
    restored = clone(plan, destination, manifest=False, check_source=check)
    # If registration fails the new media is deliberately retained, never
    # delete possibly valuable data or modify the original backup.
    profile = store.add(name, restored)
    return {"status": "profile-restored", "path": destination, "profile": profile,
            "memory_included": False}
