# SPDX-License-Identifier: MIT
"""Explicit OVMF split flash media; no firmware downloads or key enrollment."""
from contextlib import contextmanager
import os
from pathlib import Path
import stat
import unicodedata
import uuid

from .core import CompatError
from .identity import optional_fingerprint

MAX_FLASH = 4 * 1024 * 1024


def flash_path(value):
    if (not isinstance(value, str) or not os.path.isabs(value) or len(value) > 4096
            or Path(value).suffix.lower() != ".fd"
            or any(unicodedata.category(ch) in ("Cc", "Cf", "Cs") for ch in value)):
        raise CompatError("UEFI .fd 파일의 절대 경로를 지정해 주세요.")
    return Path(value)


def signature(path, info):
    return (str(path), info.st_dev, info.st_ino, info.st_uid, info.st_mode,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


@contextmanager
def flash_fd(value, writable=False, expected=None):
    path = flash_path(value)
    pin = fd = None
    try:
        if path.resolve(strict=True) != path:
            raise CompatError("UEFI 파일의 심볼릭 링크는 지원하지 않습니다.")
        pin = os.open(path, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
        info = os.fstat(pin)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid not in (0, os.getuid())
                or info.st_mode & 0o022 or not 65536 <= info.st_size < MAX_FLASH
                or info.st_size % 4096):
            raise CompatError("정규 사용자/시스템 소유 UEFI 플래시 파일이 필요합니다.")
        if writable and (info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600
                         or info.st_nlink != 1):
            raise CompatError("VM 전용 0600 NVRAM 파일이 필요합니다.")
        evidence = signature(path, info)
        if expected is not None and expected != evidence:
            raise CompatError("UEFI 플래시 파일이 승인 후 변경되었습니다.")
        fd = os.open(f"/proc/self/fd/{pin}", (os.O_RDWR if writable else os.O_RDONLY)
                     | os.O_NONBLOCK | os.O_CLOEXEC)
        if signature(path, os.fstat(fd)) != evidence or optional_fingerprint(path) != evidence:
            raise CompatError("UEFI 플래시 파일이 변경되었습니다.")
        yield fd, evidence
    except (OSError, RuntimeError) as exc:
        raise CompatError("UEFI 플래시 파일을 열 수 없습니다.") from exc
    finally:
        if fd is not None:
            os.close(fd)
        if pin is not None:
            os.close(pin)


def check_pair(code, variables):
    if (code[1:3] == variables[1:3] or code[5] <= variables[5]
            or code[5] + variables[5] not in (2 * 1024**2, 4 * 1024**2)):
        raise CompatError("서로 다른 일치하는 2MiB/4MiB OVMF CODE/VARS 쌍을 선택해 주세요.")


def _verify_copy(target, child, expected, data, links):
    """Link/unlink changes ctime; verify bytes across that transition."""
    info = os.fstat(child)
    receipt = signature(target, info)
    if (receipt[:-1] != expected[:-1] or info.st_nlink != links
            or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600
            or os.pread(child, len(data), 0) != data
            or signature(target, os.fstat(child)) != receipt):
        raise CompatError("NVRAM 복사본이 변경되었습니다.")
    return receipt


def create_vars(template, destination):
    if os.geteuid() == 0:
        raise CompatError("관리자(root) 계정에서는 NVRAM을 생성하지 않습니다.")
    target = flash_path(destination)
    directory = child = None
    temp = ".mallow-vars-" + uuid.uuid4().hex
    created = False
    owned = written = None
    try:
        if target.parent.resolve(strict=True) != target.parent:
            raise CompatError("정규 대상 폴더가 필요합니다.")
        directory = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        info = os.fstat(directory)
        parent_identity = (str(target.parent), info.st_dev, info.st_ino, info.st_uid, info.st_mode)
        if optional_fingerprint(target.parent, directory=True) != parent_identity:
            raise CompatError("NVRAM 대상 폴더가 변경되었습니다.")
        with flash_fd(template) as (source, evidence):
            data = os.pread(source, MAX_FLASH, 0)
            if len(data) != evidence[5] or signature(Path(template), os.fstat(source)) != evidence:
                raise CompatError("NVRAM 템플릿이 변경되었습니다.")
            child = os.open(temp, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                            0o600, dir_fd=directory)
            created = True
            owned = signature(target, os.fstat(child))
            # A restrictive umask must not create an unusable VM NVRAM.
            os.fchmod(child, 0o600)
            owned = signature(target, os.fstat(child))
            with os.fdopen(child, "wb", closefd=False) as stream:
                stream.write(data)
                stream.flush()
                owned = written = signature(target, os.fstat(child))
                os.fsync(stream.fileno())
            if (signature(Path(template), os.fstat(source)) != evidence
                    or optional_fingerprint(template) != evidence
                    or optional_fingerprint(target.parent, directory=True) != parent_identity):
                raise CompatError("NVRAM 템플릿 또는 대상 폴더가 변경되었습니다.")
            if (_verify_copy(target, child, written, data, 1) != written
                    or signature(target, os.stat(temp, dir_fd=directory, follow_symlinks=False)) != written):
                raise CompatError("NVRAM 임시 파일이 변경되었습니다.")
            # Publish the exact synced inode; the staging pathname can change.
            os.link(f"/proc/self/fd/{child}", target.name, dst_dir_fd=directory, follow_symlinks=True)
            # Publication happened. Never roll it back or clean up an
            # unverified stage after this point.
            created = False
            linked = _verify_copy(target, child, written, data, 2)
            if (signature(target, os.stat(temp, dir_fd=directory, follow_symlinks=False)) != linked
                    or optional_fingerprint(target) != linked
                    or optional_fingerprint(target.parent, directory=True) != parent_identity
                    or signature(target, os.fstat(child)) != linked):
                raise CompatError("NVRAM 공개 후 임시 파일 또는 대상이 변경되었습니다.")
            os.unlink(temp, dir_fd=directory)
            # Unlink also changes ctime, so prove content again before
            # capturing the final receipt for directory synchronization.
            final = _verify_copy(target, child, linked, data, 1)
            os.fsync(directory)
            if (signature(target, os.fstat(child)) != final
                    or optional_fingerprint(target) != final
                    or os.fstat(child).st_nlink != 1
                    or optional_fingerprint(target.parent, directory=True) != parent_identity):
                raise CompatError("NVRAM 공개 후 대상 폴더가 변경되었습니다.")
    except (OSError, RuntimeError) as exc:
        raise CompatError("새 NVRAM을 생성하지 못했습니다. 기존 파일은 덮어쓰지 않습니다.") from exc
    finally:
        if directory is not None:
            if created:
                try:
                    # Preserve a modified or replaced stage, even if the
                    # same inode was edited. A failed partial write may also
                    # be left for inspection rather than guessing ownership.
                    if (owned is not None and signature(target, os.fstat(child)) == owned
                            and os.fstat(child).st_nlink == 1
                            and (written is None or _verify_copy(target, child, written, data, 1) == owned)
                            and signature(target, os.stat(temp, dir_fd=directory, follow_symlinks=False)) == owned):
                        os.unlink(temp, dir_fd=directory)
                except (OSError, CompatError):
                    pass
            if child is not None:
                os.close(child)
            os.close(directory)
    return {"path": str(target), "size_bytes": len(data), "verification": "template-copy-only"}
