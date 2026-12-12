# SPDX-License-Identifier: MIT
"""Restricted standalone QCOW2 headers and offline qemu-img publication."""
import os
from pathlib import Path
import shutil
import stat
import struct
import subprocess
import uuid

from .core import CompatError, command
from .identity import file_stamp, optional_fingerprint

MAX_DISK = 2 * 1024**4
QCOW_OPTIONS = "compat=1.1,lazy_refcounts=off,cluster_size=65536,preallocation=off"
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def qcow_size(fd):
    """Return guest capacity, not container length; no metadata repair.

    Restrict to simple clean v3 images. This is a header gate, not fsck.
    QEMU still owns the complete metadata and format validation.
    """
    info = os.fstat(fd)
    header = os.pread(fd, 104, 0)
    if len(header) != 104 or not 104 <= info.st_size <= MAX_DISK:
        raise CompatError("QCOW2 헤더 또는 파일 크기를 확인해 주세요.")
    (magic, version, backing, backing_len, bits, size, crypt, l1_count, l1,
     refs, ref_clusters, snapshots, snapshot_offset, incompatible, compatible,
     autoclear, ref_order, length) = struct.unpack(">4sIQIIQIIQQIIQQQQII", header)
    if (magic != b"QFI\xfb" or version != 3 or backing or backing_len or crypt
            or snapshots or snapshot_offset or incompatible or compatible or autoclear
            or not 9 <= bits <= 21 or not 1024**2 <= size <= MAX_DISK or size % 512
            or ref_order != 4 or length not in (104, 112)):
        raise CompatError("깨끗한 독립 QCOW2 v3만 지원합니다. 외부 backing/data 파일, 암호화, 스냅샷 및 추가 기능은 지원하지 않습니다.")
    cluster = 1 << bits
    if (not l1_count or not ref_clusters or l1 < cluster or refs < cluster
            or l1 % cluster or refs % cluster or l1 + l1_count * 8 > info.st_size
            or refs + ref_clusters * cluster > info.st_size
            or l1_count * (cluster // 8) * cluster < size):
        raise CompatError("QCOW2 메타데이터 범위를 확인해 주세요.")
    first = os.pread(fd, cluster, 0)
    if len(first) != cluster or any(first[104:length]):
        raise CompatError("QCOW2 확장 헤더를 확인해 주세요.")
    seen = False
    offset = length
    while offset + 8 <= cluster:
        kind, count = struct.unpack_from(">II", first, offset)
        offset += 8
        if kind == 0 and count == 0:
            return size
        padded = (count + 7) & ~7
        # Only the optional informational feature-name table is permitted.
        if (kind != 0x6803f857 or seen or not count or count % 48
                or offset + padded > cluster):
            raise CompatError("지원하지 않는 QCOW2 헤더 확장입니다.")
        seen = True
        offset += padded
    raise CompatError("QCOW2 헤더 확장 종료 표시가 없습니다.")


def _check_stage(parent, staging, temporary, expected, *, empty=False):
    info = os.fstat(staging)
    named = os.stat(temporary, dir_fd=parent, follow_symlinks=False)
    if (not os.path.samestat(info, expected) or not os.path.samestat(named, expected)
            or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700
            or not stat.S_ISDIR(info.st_mode)):
        raise CompatError("임시 디스크 폴더가 변경되었습니다.")
    if empty:
        with os.scandir(staging) as entries:
            if next(entries, None) is not None:
                raise CompatError("임시 디스크 폴더가 비어 있지 않습니다.")


def _output_stamp(info, *, links=1):
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_nlink != links):
        raise CompatError("새 디스크 파일을 확인할 수 없습니다.")
    return file_stamp(info)


def publish_image(path, fmt, arguments, expected_size, *, source_fd=None, verify_source=None,
                  on_published=None):
    """Create in a pinned private staging directory; publish without replace.

    Passing arguments=None creates a sparse RAW image without qemu-img.
    """
    if os.geteuid() == 0:
        raise CompatError("관리자(root) 계정에서는 가상 디스크를 변경하지 않습니다.")
    path = Path(path)
    if (fmt not in ("raw", "qcow2") or not path.is_absolute()
            or (arguments is None and fmt != "raw")):
        raise CompatError("가상 디스크 형식을 확인해 주세요.")
    parent = staging = pin = fd = None
    stage_info = cleanup_stamp = None
    created = False
    temporary = ".mallow-image-" + uuid.uuid4().hex
    try:
        if str(path.parent.resolve(strict=True)) != str(path.parent):
            raise CompatError("실제 정규 폴더를 선택해 주세요.")
        parent = os.open(path.parent, DIR_FLAGS)
        directory_identity = optional_fingerprint(path.parent, directory=True)
        parent_info = os.fstat(parent)
        if (directory_identity is None or directory_identity !=
                (str(path.parent), parent_info.st_dev, parent_info.st_ino,
                 parent_info.st_uid, parent_info.st_mode)):
            raise CompatError("출력 폴더를 확인할 수 없습니다.")
        try:
            os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise CompatError("기존 디스크를 덮어쓰지 않습니다.")
        os.mkdir(temporary, 0o700, dir_fd=parent)
        created = True
        candidate = os.stat(temporary, dir_fd=parent, follow_symlinks=False)
        staging = os.open(temporary, DIR_FLAGS, dir_fd=parent)
        # Do not adopt an already populated directory, even on the same UID.
        # Cleanup ownership begins only after this admission boundary.
        _check_stage(parent, staging, temporary, candidate, empty=True)
        stage_info = candidate
        if arguments is None:
            fd = os.open("image", os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                         0o600, dir_fd=staging)
            # Keep the exclusive descriptor and record the empty file before
            # truncation so even an ENOSPC failure only cleans our own output.
            initial = os.fstat(fd)
            if initial.st_size != 0:
                raise CompatError("새 디스크 파일이 변경되었습니다.")
            cleanup_stamp = _output_stamp(initial)
            os.ftruncate(fd, expected_size)
            output_info = os.fstat(fd)
            if output_info.st_size == expected_size:
                cleanup_stamp = _output_stamp(output_info)
        else:
            binary = command("qemu-img", shutil.which)
            before = optional_fingerprint(binary)
            if before is None or optional_fingerprint(binary) != before:
                raise CompatError("qemu-img 실행 파일을 확인할 수 없습니다.")
            _check_stage(parent, staging, temporary, stage_info, empty=True)
            if optional_fingerprint(path.parent, directory=True) != directory_identity:
                raise CompatError("출력 폴더가 변경되었습니다.")
            result = subprocess.run([binary, *arguments], cwd=f"/proc/self/fd/{staging}",
                                    pass_fds=() if source_fd is None else (source_fd,),
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, shell=False, check=False, timeout=300)
            # Observe and pin output before source validation (which may run
            # arbitrary checks). Never open a replacement device/FIFO for I/O.
            _check_stage(parent, staging, temporary, stage_info)
            try:
                pin = os.open("image", os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=staging)
            except FileNotFoundError:
                if result.returncode != 0:
                    raise CompatError("qemu-img 작업에 실패했습니다. 새 디스크를 등록하지 않았습니다.")
                raise
            output_info = os.fstat(pin)
            cleanup_stamp = _output_stamp(output_info)
            if result.returncode != 0:
                raise CompatError("qemu-img 작업에 실패했습니다. 새 디스크를 등록하지 않았습니다.")
            if verify_source is not None:
                verify_source()
            if (_output_stamp(os.fstat(pin)) != cleanup_stamp
                    or _output_stamp(os.stat("image", dir_fd=staging, follow_symlinks=False)) != cleanup_stamp):
                raise CompatError("검사 중 디스크가 변경되었습니다.")
            fd = os.open(f"/proc/self/fd/{pin}", os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
            if _output_stamp(os.fstat(fd)) != cleanup_stamp:
                raise CompatError("검사 중 디스크가 변경되었습니다.")
        size = qcow_size(fd) if fmt == "qcow2" else output_info.st_size
        if size != expected_size:
            raise CompatError("생성된 디스크 용량이 요청과 다릅니다.")
        if _output_stamp(os.fstat(fd)) != cleanup_stamp:
            raise CompatError("검사 중 디스크가 변경되었습니다.")
        os.fchmod(fd, 0o600)
        written = _output_stamp(os.fstat(fd))
        # chmod legitimately changes mode/ctime, not content size or mtime.
        if (written[:3] != cleanup_stamp[:3] or written[4:6] != cleanup_stamp[4:6]
                or stat.S_IMODE(written[3]) != 0o600):
            raise CompatError("디스크 권한 설정 중 파일이 변경되었습니다.")
        cleanup_stamp = written
        os.fsync(fd)
        info = os.fstat(parent)
        if ((str(path.parent), info.st_dev, info.st_ino, info.st_uid, info.st_mode) != directory_identity
                or optional_fingerprint(path.parent, directory=True) != directory_identity):
            raise CompatError("출력 폴더가 변경되었습니다.")
        if verify_source is not None:
            verify_source()
        _check_stage(parent, staging, temporary, stage_info)
        if (_output_stamp(os.fstat(fd)) != written
                or _output_stamp(os.stat("image", dir_fd=staging, follow_symlinks=False)) != written
                or optional_fingerprint(path.parent, directory=True) != directory_identity):
            raise CompatError("공개할 디스크 또는 임시 폴더가 변경되었습니다.")
        # Link the verified inode, not a name that can be replaced between
        # the check and publication. Keep its descriptor through final sync.
        os.link(f"/proc/self/fd/{fd}", path.name, dst_dir_fd=parent, follow_symlinks=True)
        cleanup_stamp = None  # Publication happened; never roll it back.
        linked = _output_stamp(os.fstat(fd), links=2)
        _check_stage(parent, staging, temporary, stage_info)
        if (linked[:-1] != written[:-1]
                or file_stamp(os.stat("image", dir_fd=staging, follow_symlinks=False)) != linked
                or file_stamp(os.stat(path.name, dir_fd=parent, follow_symlinks=False)) != linked
                or optional_fingerprint(path.parent, directory=True) != directory_identity
                or _output_stamp(os.fstat(fd), links=2) != linked):
            raise CompatError("임시 디스크 이름이 변경되었습니다. 출력 폴더를 확인해 주세요.")
        os.unlink("image", dir_fd=staging)
        receipt = _output_stamp(os.fstat(fd))
        # Hard-link publication and unlink legitimately change ctime.
        if receipt[:-1] != linked[:-1]:
            raise CompatError("공개된 디스크가 변경되었습니다.")
        _check_stage(parent, staging, temporary, stage_info, empty=True)
        os.rmdir(temporary, dir_fd=parent)
        created = False
        os.fsync(parent)
        if (_output_stamp(os.fstat(fd)) != receipt
                or file_stamp(os.stat(path.name, dir_fd=parent, follow_symlinks=False)) != receipt
                or optional_fingerprint(path.parent, directory=True) != directory_identity):
            raise CompatError("공개된 디스크 또는 출력 폴더가 변경되었습니다. 직접 확인해 주세요.")
        # Internal backup callers carry this exact receipt across later media
        # copies and manifest publication without a new pathname observation.
        if on_published is not None:
            on_published(receipt)
        return {"path": str(path), "format": fmt, "size_bytes": size,
                "warning": "게스트 데이터에 따라 실제 호스트 저장 공간이 사용됩니다."}
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        raise CompatError("디스크 작업 실패 또는 300초 제한 초과. 기존 파일은 덮어쓰지 않습니다.") from exc
    finally:
        if staging is not None:
            try:
                # RAW retains its creation descriptor. Tool output is pinned
                # before source checks and may not have a readable fd yet.
                if cleanup_stamp is not None:
                    _check_stage(parent, staging, temporary, stage_info)
                    owned_fd = pin if pin is not None else fd
                    if (_output_stamp(os.fstat(owned_fd)) == cleanup_stamp
                            and _output_stamp(os.stat("image", dir_fd=staging,
                                                      follow_symlinks=False)) == cleanup_stamp):
                        os.unlink("image", dir_fd=staging)
            except (OSError, CompatError):
                pass
            os.close(staging)
        if fd is not None:
            os.close(fd)
        if pin is not None:
            os.close(pin)
        if parent is not None:
            if created and stage_info is not None:
                try:
                    if os.path.samestat(stage_info, os.stat(temporary, dir_fd=parent, follow_symlinks=False)):
                        os.rmdir(temporary, dir_fd=parent)
                except OSError:
                    pass
            os.close(parent)
