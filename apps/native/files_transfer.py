"""Bounded local regular-file copy, published atomically without replacement."""
import os
from pathlib import Path
import stat
import uuid

MAX_COPY_BYTES = 2 * 1024 ** 3


class CopyCancelled(RuntimeError):
    pass


def identity(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def directory_identity(info):
    return (info.st_dev, info.st_ino)


def copy_file(source, expected, source_directory, destination, destination_directory, *,
              progress=None, cancelled=None):
    """Return False only if publication succeeded but directory sync failed."""
    def check_cancelled():
        if cancelled is not None and cancelled():
            raise CopyCancelled("copy cancelled")

    check_cancelled()
    source, destination = Path(source), Path(destination)
    if not source.is_absolute() or not destination.is_absolute() or not source.name:
        raise ValueError('invalid path')
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    src = os.open(source.parent, flags)
    try:
        dst = os.open(destination, flags)
        try:
            if (directory_identity(os.fstat(src)) != source_directory
                    or directory_identity(os.fstat(dst)) != destination_directory):
                raise ValueError('directory changed')
            if source_directory == destination_directory:
                raise ValueError('same directory')
            pinned = os.open(source.name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=src)
            try:
                info = os.fstat(pinned)
                if not stat.S_ISREG(info.st_mode) or identity(info) != expected:
                    raise ValueError('source changed')
                try:
                    os.stat(source.name, dir_fd=dst, follow_symlinks=False)
                except FileNotFoundError:
                    pass
                else:
                    raise FileExistsError(source.name)
                if info.st_size > MAX_COPY_BYTES:
                    raise ValueError('copy limit')
                fd = os.open(f'/proc/self/fd/{pinned}', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
                try:
                    if identity(os.fstat(fd)) != expected:
                        raise ValueError('source changed')
                    temporary = '.mallow-copy-' + uuid.uuid4().hex
                    out = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                                  0o600, dir_fd=dst)
                    try:
                        with os.fdopen(out, 'wb') as stream:
                            remaining = info.st_size
                            if progress is not None:
                                progress(0, info.st_size)
                            while remaining:
                                check_cancelled()
                                chunk = os.read(fd, min(remaining, 1024 * 1024))
                                if not chunk:
                                    raise ValueError('source truncated')
                                stream.write(chunk)
                                remaining -= len(chunk)
                                if progress is not None:
                                    progress(info.st_size - remaining, info.st_size)
                            if os.read(fd, 1) or identity(os.fstat(fd)) != expected:
                                raise ValueError('source changed')
                            stream.flush()
                            os.fsync(stream.fileno())
                        if identity(os.stat(source.name, dir_fd=src, follow_symlinks=False)) != expected:
                            raise ValueError('source changed')
                        check_cancelled()
                        # Atomic, no-replacement publish on the pinned directory.
                        os.link(temporary, source.name, src_dir_fd=dst, dst_dir_fd=dst, follow_symlinks=False)
                    finally:
                        os.unlink(temporary, dir_fd=dst)
                    try:
                        os.fsync(dst)
                    except OSError:
                        return False
                    return True
                finally:
                    os.close(fd)
            finally:
                os.close(pinned)
        finally:
            os.close(dst)
    finally:
        os.close(src)


class MoveUnsupported(ValueError):
    pass


class MoveUncertain(ValueError):
    """Rename happened, but the resulting entry could not be verified."""


def _rename_new(src, name, dst):
    import ctypes
    import errno

    rename = getattr(ctypes.CDLL(None, use_errno=True), 'renameat2', None)
    if rename is None:
        raise MoveUnsupported('renameat2 unavailable')
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    encoded = os.fsencode(name)
    if rename(src, encoded, dst, encoded, 1):
        code = ctypes.get_errno()
        if code in (errno.EXDEV, errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP):
            raise MoveUnsupported('no atomic no-replacement move')
        raise OSError(code, os.strerror(code), name)


def move_file(source, expected, source_directory, destination, destination_directory):
    """Same-filesystem move only. Never fall back to copy and unlink."""
    source, destination = Path(source), Path(destination)
    if not source.is_absolute() or not destination.is_absolute() or not source.name:
        raise ValueError('invalid path')
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    src = os.open(source.parent, flags)
    try:
        dst = os.open(destination, flags)
        try:
            if (directory_identity(os.fstat(src)) != source_directory
                    or directory_identity(os.fstat(dst)) != destination_directory
                    or source_directory == destination_directory):
                raise ValueError('directory changed or same directory')
            info = os.stat(source.name, dir_fd=src, follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode) or identity(info) != expected:
                raise ValueError('source changed')
            if info.st_dev != os.fstat(dst).st_dev:
                raise MoveUnsupported('different filesystems')
            _rename_new(src, source.name, dst)
            try:
                moved = os.stat(source.name, dir_fd=dst, follow_symlinks=False)
                # Rename may change ctime; check the remaining identity fields.
                if not stat.S_ISREG(moved.st_mode) or identity(moved)[:4] != expected[:4]:
                    raise MoveUncertain('destination changed')
            except OSError as exc:
                raise MoveUncertain('destination unavailable') from exc
            try:
                os.fsync(src)
                os.fsync(dst)
            except OSError:
                return False
            return True
        finally:
            os.close(dst)
    finally:
        os.close(src)
