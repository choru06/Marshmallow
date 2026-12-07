"""Shared local file boundaries for note backups and documents."""
from contextlib import contextmanager
import errno
import os
from pathlib import Path
import stat
import tempfile

from .notes_store import NotesError


@contextmanager
def publish_new_file(path):
    """Write a private temporary file and publish without replacing a name."""
    path = Path(path)
    fd, temporary = tempfile.mkstemp(prefix=".mallow-notes-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as target:
            yield target
            target.flush()
            os.fsync(target.fileno())
        os.link(temporary, path)
    finally:
        os.unlink(temporary)


def _read_stamp(info):
    # Ignore atime: reading the file may update it. ctime also detects
    # same-size edits that preserve the original modification time.
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def read_regular_file(path, max_bytes, invalid_code, limit_code):
    # Pin the selected inode without opening a device or FIFO for reading.
    pinned = os.open(path, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        info = os.fstat(pinned)
        if stat.S_ISLNK(info.st_mode):
            raise OSError(errno.ELOOP, os.strerror(errno.ELOOP), path)
        if not stat.S_ISREG(info.st_mode):
            raise NotesError(invalid_code)
        if info.st_size > max_bytes:
            raise NotesError(limit_code)
        # Reopen only the verified inode, never look up the original path again.
        fd = os.open(f'/proc/self/fd/{pinned}', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(fd, "rb") as source:
            opened = os.fstat(source.fileno())
            if opened.st_size > max_bytes:
                raise NotesError(limit_code)
            if not stat.S_ISREG(opened.st_mode) or _read_stamp(info) != _read_stamp(opened):
                raise NotesError("import-file-changed")
            raw = source.read(max_bytes + 1)
            after = os.fstat(source.fileno())
    finally:
        os.close(pinned)
    if len(raw) > max_bytes or after.st_size > max_bytes:
        raise NotesError(limit_code)
    # Reject a moving source before parsing or inserting any notes. Use the
    # same opened descriptor, not a fresh lookup of the path. This detects
    # observed changes; it does not provide a filesystem snapshot.
    if _read_stamp(info) != _read_stamp(after):
        raise NotesError("import-file-changed")
    return raw
