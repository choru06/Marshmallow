"""Archive-specific Linux filesystem primitives from the ZIP branch.

Keep this contract independent of the integrated file manager's transfer engine.
Only the operations used by ZIP creation/extraction are retained.
"""
import ctypes
import errno
import os
import stat

CHUNK = 1024 * 1024


class CopyCancelled(RuntimeError):
    pass


def check_cancel(cancel):
    if cancel.is_set():
        raise CopyCancelled('copy cancelled')

def directory_identity(info):
    return (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))


def entry_identity(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)

def _rename_noreplace(source_fd, name, destination_fd, cancel=None):
    libc = ctypes.CDLL(None, use_errno=True)
    rename = getattr(libc, 'renameat2', None)
    if rename is None:
        raise OSError(errno.ENOSYS, 'renameat2 unavailable')
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                       ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    encoded = os.fsencode(name)
    # Cancellation may arrive during final observations or libc preparation.
    # Once rename succeeds, finish verification rather than rolling back.
    if cancel is not None:
        check_cancel(cancel)
    if rename(source_fd, encoded, destination_fd, encoded, 1):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), name)

MAX_ENTRIES = 5000
MAX_DEPTH = 32
FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def _plan(root, expected, destination_id, cancel, *, max_entries=None, max_depth=None):
    max_entries = MAX_ENTRIES if max_entries is None else max_entries
    max_depth = MAX_DEPTH if max_depth is None else max_depth
    rows, seen = [], set()

    def visit(fd, relative, identity, depth):
        if cancel is not None:
            check_cancel(cancel)
        if depth > max_depth or len(rows) >= max_entries:
            raise ValueError('folder copy limit exceeded')
        info = os.fstat(fd)
        key = directory_identity(info)
        if (entry_identity(info) != identity or info.st_dev != expected[0]
                or key in seen or key == destination_id):
            raise ValueError('changed directory, mount, cycle or nested destination')
        seen.add(key)
        rows.append((relative, True, identity))
        with os.scandir(fd) as entries:
            for item in entries:
                if cancel is not None:
                    check_cancel(cancel)
                if len(rows) >= max_entries:
                    raise ValueError('folder copy limit exceeded')
                item.name.encode('utf-8')
                child = item.stat(follow_symlinks=False)
                path = os.path.join(relative, item.name)
                child_id = entry_identity(child)
                if stat.S_ISDIR(child.st_mode):
                    child_fd = os.open(item.name, FLAGS, dir_fd=fd)
                    try:
                        visit(child_fd, path, child_id, depth + 1)
                    finally:
                        os.close(child_fd)
                elif stat.S_ISREG(child.st_mode) and child.st_dev == expected[0]:
                    rows.append((path, False, child_id))
                else:
                    raise ValueError('links, special files and nested mounts unsupported')
        if entry_identity(os.fstat(fd)) != identity:
            raise ValueError('directory changed during scan')

    visit(root, '', expected, 0)
    return tuple(sorted(rows))
