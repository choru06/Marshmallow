# SPDX-License-Identifier: MIT
"""Explicit software TPM 2.0 sidecar with private persistent state."""
from contextlib import contextmanager
import fcntl
import hashlib
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import time
import unicodedata

from .core import CompatError
from .identity import optional_fingerprint

SOCKET_OPTION = "socket,id=chrtpm,path=__MALLOW_TPM_SOCKET__"
STATE_FILES = {".lock", "tpm2-00.permall", "tpm2-00.volatil", "tpm2-00.savestate"}
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def state_path(value):
    if (not isinstance(value, str) or not os.path.isabs(value) or len(value) > 4096
            or any(unicodedata.category(ch) in ("Cc", "Cf", "Cs") for ch in value)
            or str(Path(value)) != value or ".." in Path(value).parts or value == "/"):
        raise CompatError("TPM 전용 상태 폴더의 정규 절대 경로를 지정해 주세요.")
    return Path(value)


def create_state(value):
    if os.geteuid() == 0:
        raise CompatError("관리자(root) 계정에서는 TPM 환경을 만들지 않습니다.")
    path = state_path(value)
    try:
        if str(path.parent.resolve(strict=True)) != str(path.parent):
            raise CompatError("실제 정규 부모 폴더를 선택해 주세요.")
        fd = os.open(path.parent, DIR_FLAGS)
        try:
            info = os.fstat(fd)
            parent_identity = (str(path.parent), info.st_dev, info.st_ino, info.st_uid, info.st_mode)
            if optional_fingerprint(path.parent, directory=True) != parent_identity:
                raise CompatError("TPM 대상 부모 폴더가 변경되었습니다.")
            os.mkdir(path.name, 0o700, dir_fd=fd)
            candidate = os.stat(path.name, dir_fd=fd, follow_symlinks=False)
            child = os.open(path.name, DIR_FLAGS, dir_fd=fd)
            try:
                info = os.fstat(child)
                identity = (str(path), info.st_dev, info.st_ino, info.st_uid, info.st_mode)
                if (not os.path.samestat(candidate, info) or info.st_uid != os.getuid()
                        or stat.S_IMODE(info.st_mode) != 0o700):
                    raise CompatError("TPM 상태 폴더 권한을 확인할 수 없습니다.")
                if snapshot(child, path)[-1]:
                    raise CompatError("새 TPM 상태 폴더가 비어 있지 않습니다.")
                os.fsync(child)
                os.fsync(fd)
                if (optional_fingerprint(path.parent, directory=True) != parent_identity
                        or snapshot(child, path) != (*identity, (), ())
                        or _directory_stamp(os.fstat(child)) != _directory_stamp(info)):
                    raise CompatError("TPM 상태 폴더가 생성 중 변경되었습니다.")
            finally:
                os.close(child)
        finally:
            os.close(fd)
    except (OSError, RuntimeError) as exc:
        raise CompatError("새 TPM 상태 폴더를 만들 수 없습니다. 기존 폴더는 변경하지 않습니다.") from exc
    return {"path": str(path), "verification": "directory-created"}


def _directory_stamp(info):
    return (info.st_dev, info.st_ino, info.st_uid, info.st_mode,
            info.st_mtime_ns, info.st_ctime_ns)


def _state_file_stamp(name, meta):
    if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.getuid()
            or meta.st_nlink != 1 or meta.st_mode & 0o022 or meta.st_size > 16 * 1024**2):
        raise CompatError("TPM 상태 파일이 안전한 일반 파일이 아닙니다.")
    return (name, meta.st_dev, meta.st_ino, meta.st_uid, meta.st_mode,
            meta.st_size, meta.st_mtime_ns, meta.st_ctime_ns)


def _state_file_digest(directory, stamp):
    """Read only the bounded regular file identified by the directory scan."""
    name = stamp[0]
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    fd = os.open(name, flags, dir_fd=directory)
    try:
        info = os.fstat(fd)
        if _state_file_stamp(name, info) != stamp:
            raise CompatError("TPM 상태 파일이 검사 중 변경되었습니다.")
        digest = hashlib.sha256()
        remaining = info.st_size
        while remaining:
            chunk = os.read(fd, min(remaining, 128 * 1024))
            if not chunk:
                raise CompatError("TPM 상태 파일을 끝까지 읽을 수 없습니다.")
            digest.update(chunk)
            remaining -= len(chunk)
        if _state_file_stamp(name, os.fstat(fd)) != stamp:
            raise CompatError("TPM 상태 파일이 검사 중 변경되었습니다.")
        return digest.hexdigest()
    finally:
        os.close(fd)


def snapshot(fd, path):
    info = os.fstat(fd)
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise CompatError("TPM 상태 폴더는 현재 사용자 소유의 0700 폴더여야 합니다.")
    identity = (str(path), info.st_dev, info.st_ino, info.st_uid, info.st_mode)
    files = []
    with os.scandir(fd) as entries:
        for entry in entries:
            if entry.name not in STATE_FILES:
                raise CompatError("TPM 전용 폴더에 알 수 없는 파일이 있습니다.")
            files.append(_state_file_stamp(entry.name, entry.stat(follow_symlinks=False)))
    # Same-size writes can share both timestamps. Check the bytes on each
    # side of the path lookup, including when there is no prior approval.
    files = tuple(sorted(files))
    digests = tuple(_state_file_digest(fd, entry) for entry in files)
    if optional_fingerprint(path, directory=True) != identity:
        raise CompatError("TPM 상태 폴더가 변경되었습니다.")
    # At most four names. Detect changed content/metadata as well as entries
    # added, removed or renamed during the observed snapshot.
    for observed, digest in zip(files, digests):
        if _state_file_digest(fd, observed) != digest:
            raise CompatError("TPM 상태 파일이 검사 중 변경되었습니다.")
        current = os.stat(observed[0], dir_fd=fd, follow_symlinks=False)
        if _state_file_stamp(observed[0], current) != observed:
            raise CompatError("TPM 상태 파일이 검사 중 변경되었습니다.")
    if (_directory_stamp(os.fstat(fd)) != _directory_stamp(info)
            or _directory_stamp(path.lstat()) != _directory_stamp(info)):
        raise CompatError("TPM 상태 폴더가 검사 중 변경되었습니다.")
    # Profiles use the first five fields and backup consumes the final stamps.
    return (*identity, digests, files)


@contextmanager
def state_fd(value, expected=None, *, exclusive=False):
    path = state_path(value)
    fd = None
    try:
        if str(path.resolve(strict=True)) != str(path):
            raise CompatError("TPM 상태 폴더는 심볼릭 링크일 수 없습니다.")
        fd = os.open(path, DIR_FLAGS)
        fcntl.flock(fd, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        evidence = snapshot(fd, path)
        if expected is not None and evidence != expected:
            raise CompatError("승인한 TPM 상태가 변경되었습니다. 다시 계획을 확인해 주세요.")
    except (OSError, RuntimeError) as exc:
        if fd is not None:
            os.close(fd)
        raise CompatError("TPM 상태 폴더를 열거나 잠글 수 없습니다.") from exc
    except BaseException:
        if fd is not None:
            os.close(fd)
        raise
    try:
        yield fd, evidence
    finally:
        os.close(fd)


def wait_socket(process, path, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise CompatError("swtpm 초기화가 실패했습니다.")
        try:
            info = path.lstat()
            if (not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_mode & 0o077):
                raise CompatError("TPM 소켓을 확인할 수 없습니다.")
            return
        except FileNotFoundError:
            time.sleep(0.05)
    raise CompatError("swtpm 소켓 준비 시간이 초과되었습니다.")


def stop_child(process):
    if process.poll() is not None:
        return
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=2)


@contextmanager
def tpm_session(binary, state, expected, binary_expected=None):
    """Start only the owned foreground sidecar; never touch a physical TPM."""
    if os.geteuid() == 0:
        raise CompatError("관리자(root) 계정에서는 TPM을 실행하지 않습니다.")
    with state_fd(state, expected, exclusive=True) as (fd, evidence):
        path = state_path(state)
        with tempfile.TemporaryDirectory(prefix="mallow-tpm-", dir="/tmp") as temporary:
            socket = Path(temporary) / "ctrl"
            process = None
            try:
                if binary_expected is not None and optional_fingerprint(binary) != binary_expected:
                    raise CompatError("swtpm 실행 파일이 변경되었습니다.")
                # Binary lookup and socket setup may span changes to approved state.
                if snapshot(fd, path) != evidence:
                    raise CompatError("승인한 TPM 상태가 시작 전에 변경되었습니다.")
                process = subprocess.Popen(
                    [binary, "socket", "--tpm2", "--tpmstate", "dir=.,mode=0600",
                     "--ctrl", f"type=unixio,path={socket},mode=0600", "--terminate"],
                    cwd=f"/proc/self/fd/{fd}", pass_fds=(fd,), shell=False,
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                wait_socket(process, socket)
                # The sidecar may legitimately initialize state files. Check
                # their safety and directory ownership, not old content stamps.
                if snapshot(fd, path)[:5] != evidence[:5] or process.poll() is not None:
                    raise CompatError("TPM 준비 중 상태 폴더 또는 프로세스가 변경되었습니다.")
                yield str(socket)
            except OSError as exc:
                raise CompatError("swtpm을 시작하지 못했습니다.") from exc
            finally:
                # Includes failure after the socket appeared but before readiness.
                if process is not None:
                    stop_child(process)
