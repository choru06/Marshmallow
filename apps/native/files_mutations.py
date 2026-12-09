"""Explicit same-directory mutations with no replacement (Linux)."""
import ctypes
import errno
import os
import stat
from contextlib import contextmanager


class MutationCheckRequired(RuntimeError):
    """A mutation ran, but its durable result could not be confirmed."""


def directory_identity(info):
    return (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))


def entry_identity(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def verify_published_entry(directory, path, expected_directory, name, expected):
    """Check the published name on the pinned directory and its selected path.

    Publication may already have happened. Callers must not roll back or
    delete an observed replacement; this is an observation, not a lease.
    """
    if (entry_identity(os.stat(name, dir_fd=directory, follow_symlinks=False)) != expected
            or directory_identity(os.lstat(path)) != expected_directory):
        raise ValueError('published entry or destination changed')


def validate_name(name):
    if (type(name) is not str or not name or name in ('.', '..')
            or name != name.strip() or '/' in name
            or any(ord(c) < 32 or 127 <= ord(c) <= 159
                   or c in '\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069' for c in name)
            or len(name.encode('utf-8')) > 255):
        raise ValueError('invalid entry name')
    return name


@contextmanager
def open_directory(path, expected):
    if not isinstance(path, str) or not os.path.isabs(path):
        raise ValueError('invalid directory')
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        if directory_identity(os.fstat(fd)) != expected or directory_identity(os.lstat(path)) != expected:
            raise ValueError('directory changed')
        yield fd
    finally:
        os.close(fd)


def create_folder(path, expected, name):
    validate_name(name)
    with open_directory(path, expected) as fd:
        # mkdir is already exclusive: existing files, folders and links fail.
        os.mkdir(name, mode=0o777, dir_fd=fd)
        # The selected path may have moved while mkdir used the pinned fd.
        # Do not claim success or remove anything after an observed race.
        try:
            created = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if not stat.S_ISDIR(created.st_mode):
                raise ValueError('created directory changed')
            receipt = entry_identity(created)
            child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
            try:
                if entry_identity(os.fstat(child)) != receipt:
                    raise ValueError('created directory changed')
                os.fsync(child)
                os.fsync(fd)
                verify_published_entry(fd, path, expected, name, receipt)
            finally:
                os.close(child)
        except (OSError, ValueError) as error:
            raise MutationCheckRequired('folder result unconfirmed') from error


def rename_entry(path, expected, old, source_identity, new):
    validate_name(old)
    validate_name(new)
    if old == new:
        raise ValueError('unchanged name')
    # Do not fall back to os.rename(), which can silently replace a target.
    libc = ctypes.CDLL(None, use_errno=True)
    rename = getattr(libc, 'renameat2', None)
    if rename is None:
        raise OSError(errno.ENOSYS, 'no exclusive rename')
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    with open_directory(path, expected) as fd:
        # Pin the approved inode so a replacement cannot be mistaken for it
        # after rename. O_PATH does not open a device or FIFO for I/O.
        pinned = os.open(old, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
        try:
            info = os.fstat(pinned)
            if (not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode))
                    or entry_identity(info) != source_identity):
                raise ValueError('entry changed or unsupported')
            # The selected path can move while the approved source is pinned.
            if directory_identity(os.lstat(path)) != expected:
                raise ValueError('directory changed')
            # Re-observe the source name after pinning and checking the directory.
            if entry_identity(os.stat(old, dir_fd=fd, follow_symlinks=False)) != source_identity:
                raise ValueError('source entry changed')
            # Linux RENAME_NOREPLACE protects the destination atomically.
            # Source stat and rename are separate syscalls; detect observed
            # races afterward rather than attempting an unsafe rollback.
            if rename(fd, os.fsencode(old), fd, os.fsencode(new), 1) != 0:
                error = ctypes.get_errno()
                raise OSError(error, os.strerror(error))
            try:
                receipt = entry_identity(os.fstat(pinned))
                # Rename legitimately changes ctime, but not the other fields.
                if receipt[:-1] != source_identity[:-1]:
                    raise ValueError('renamed entry changed')
                verify_published_entry(fd, path, expected, new, receipt)
                os.fsync(fd)
                verify_published_entry(fd, path, expected, new, receipt)
            except (OSError, ValueError) as error:
                raise MutationCheckRequired('rename result unconfirmed') from error
        finally:
            os.close(pinned)
