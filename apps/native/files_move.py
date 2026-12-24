"""Same-filesystem no-replace moves, sharing the file operation identities."""
import ctypes
import errno
import os
import stat

from .files_copy import check_cancel
from .files_mutations import directory_identity, entry_identity, verify_published_entry


class MoveUncertain(ValueError):
    """Rename committed, but the resulting paths or inode could not be verified."""


class CrossDeviceMove(OSError):
    """A cross-device rejection witnessed before publication, not a late I/O error."""


def _rename_noreplace(source_fd, name, destination_fd, cancel=None, revalidate=None):
    libc = ctypes.CDLL(None, use_errno=True)
    rename = getattr(libc, 'renameat2', None)
    if rename is None:
        raise OSError(errno.ENOSYS, 'renameat2 unavailable')
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                       ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    encoded = os.fsencode(name)
    # Preparation can block or span a cancellation. Re-observe the selected
    # names only after the libc entry point and arguments are ready.
    if cancel is not None:
        check_cancel(cancel)
    if revalidate is not None:
        revalidate()
        # Path observations can also span cancellation.
        if cancel is not None:
            check_cancel(cancel)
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
            pinned = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=source_fd)
            try:
                info = os.fstat(pinned)
                if not stat.S_ISREG(info.st_mode) or entry_identity(info) != expected:
                    raise ValueError('source changed')
                check_cancel(cancel)

                def revalidate():
                    if (entry_identity(os.stat(name, dir_fd=source_fd, follow_symlinks=False)) != expected
                            or directory_identity(os.lstat(parent)) != source_directory
                            or directory_identity(os.lstat(destination)) != destination_id):
                        raise ValueError('source or destination changed')

                # RENAME_NOREPLACE protects the destination atomically, not the
                # source name. Keep the approved inode pinned through the syncs.
                try:
                    if actual[0] != source_directory[0]:
                        raise OSError(errno.EXDEV, 'cross-device move unsupported')
                    _rename_noreplace(source_fd, name, destination_fd, cancel, revalidate)
                except OSError as error:
                    if error.errno != errno.EXDEV:
                        raise
                    # Equal device numbers need not mean the same mount. Never
                    # promote EXDEV from verification, sync or close to an offer.
                    revalidate()
                    check_cancel(cancel)
                    raise CrossDeviceMove(errno.EXDEV, 'cross-device move unsupported') from error
                try:
                    receipt = entry_identity(os.fstat(pinned))
                except OSError:
                    receipt = None
                synced = True
                for fd in (destination_fd, source_fd):
                    try:
                        os.fsync(fd)
                    except OSError:
                        synced = False
                try:
                    if receipt is None or receipt[:-1] != expected[:-1]:
                        raise ValueError('moved file changed')
                    if entry_identity(os.fstat(pinned)) != receipt:
                        raise ValueError('moved file changed during sync')
                    verify_published_entry(destination_fd, destination, destination_id, name, receipt)
                    if directory_identity(os.lstat(parent)) != source_directory:
                        raise ValueError('source directory changed after move')
                except (OSError, ValueError) as error:
                    raise MoveUncertain('move committed; check both directories') from error
                return synced
            finally:
                os.close(pinned)
        finally:
            os.close(destination_fd)
    finally:
        os.close(source_fd)
