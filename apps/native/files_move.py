"""Same-filesystem no-replace moves, sharing the file operation identities."""
import ctypes
import errno
import os
import stat

from .files_copy import check_cancel
from .files_mutations import directory_identity, entry_identity, verify_published_entry


def _rename_noreplace(source_fd, name, destination_fd):
    libc = ctypes.CDLL(None, use_errno=True)
    rename = getattr(libc, 'renameat2', None)
    if rename is None:
        raise OSError(errno.ENOSYS, 'renameat2 unavailable')
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                       ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    encoded = os.fsencode(name)
    if rename(source_fd, encoded, destination_fd, encoded, 1):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), name)


def move_file(source, expected, source_directory, destination, destination_id, cancel):
    """Move one regular file without a copy/unlink fallback."""
    if not os.path.isabs(source) or not os.path.isabs(destination):
        raise ValueError('invalid path')
    parent, name = os.path.split(source)
    if not name or name in ('.', '..'):
        raise ValueError('invalid name')
    check_cancel(cancel)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    source_fd = os.open(parent, flags)
    try:
        if directory_identity(os.fstat(source_fd)) != source_directory:
            raise ValueError('source directory changed')
        destination_fd = os.open(destination, flags)
        try:
            actual = directory_identity(os.fstat(destination_fd))
            if actual != destination_id:
                raise ValueError('destination directory changed')
            if actual == source_directory:
                raise FileExistsError(errno.EEXIST, 'same directory', name)
            if actual[0] != source_directory[0]:
                raise OSError(errno.EXDEV, 'cross-device move unsupported')
            info = os.stat(name, dir_fd=source_fd, follow_symlinks=False)
            if (not stat.S_ISREG(info.st_mode) or entry_identity(info) != expected
                    or directory_identity(os.lstat(parent)) != source_directory
                    or directory_identity(os.lstat(destination)) != destination_id):
                raise ValueError('source or destination changed')
            check_cancel(cancel)
            # The destination is atomically protected; source stat and rename
            # remain separate syscalls, so external writers may race them.
            _rename_noreplace(source_fd, name, destination_fd)
            # Rename may race a source replacement; observe the moved
            # identity before the barriers and verify it again afterward.
            try:
                receipt = entry_identity(os.stat(name, dir_fd=destination_fd, follow_symlinks=False))
            except OSError:
                receipt = None
            synced = True
            for fd in (destination_fd, source_fd):
                try:
                    os.fsync(fd)
                except OSError:
                    synced = False
            if receipt is None or receipt[:-1] != expected[:-1]:
                raise ValueError('moved file changed')
            verify_published_entry(destination_fd, destination, destination_id, name, receipt)
            if directory_identity(os.lstat(parent)) != source_directory:
                raise ValueError('source directory changed after move')
            return synced
        finally:
            os.close(destination_fd)
    finally:
        os.close(source_fd)
