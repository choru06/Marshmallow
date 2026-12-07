"""Same-filesystem, no-replace file moves using Linux renameat2."""
import ctypes
import errno
import os
import stat

from .files_copy import copy_identity, directory_identity

RENAME_NOREPLACE = 1


def _rename_noreplace(source_fd, name, destination_fd):
    libc = ctypes.CDLL(None, use_errno=True)
    try:
        rename = libc.renameat2
    except AttributeError:
        raise OSError(errno.ENOSYS, 'renameat2 unavailable') from None
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                       ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    encoded = os.fsencode(name)
    if rename(source_fd, encoded, destination_fd, encoded, RENAME_NOREPLACE) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), name)


def move_file(source, expected, expected_source_directory, destination,
              expected_directory, control):
    """Never fall back to copy+unlink; commit is a single kernel operation.

    The last stat and rename are separate syscalls: an external process with
    write access to the source directory may still race them. Directory FDs
    pin directories, not their names in the surrounding filesystem.
    """
    if not os.path.isabs(source) or not os.path.isabs(destination):
        raise ValueError('invalid path')
    parent, name = os.path.split(source)
    if not name or name in ('.', '..'):
        raise ValueError('invalid name')
    control.check()
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    source_fd = os.open(parent, flags)
    try:
        if directory_identity(os.fstat(source_fd)) != expected_source_directory:
            raise ValueError('source directory changed')
        destination_fd = os.open(destination, flags)
        try:
            actual_destination = directory_identity(os.fstat(destination_fd))
            if actual_destination != expected_directory:
                raise ValueError('destination directory changed')
            if actual_destination == expected_source_directory:
                raise FileExistsError(errno.EEXIST, 'same directory', name)
            if actual_destination[0] != expected_source_directory[0]:
                raise OSError(errno.EXDEV, 'cross-device move unsupported')
            control.check()
            info = os.stat(name, dir_fd=source_fd, follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode) or copy_identity(info) != expected:
                raise ValueError('source changed')
            _rename_noreplace(source_fd, name, destination_fd)
            # Rename already committed; sync both directories even if one fails.
            synced = True
            for fd in (destination_fd, source_fd):
                try:
                    os.fsync(fd)
                except OSError:
                    synced = False
            return 'published' if synced else 'published-unsynced'
        finally:
            os.close(destination_fd)
    finally:
        os.close(source_fd)
