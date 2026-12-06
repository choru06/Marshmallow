"""Shared local file boundaries for note backups and documents."""
from contextlib import contextmanager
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


def read_regular_file(path, max_bytes, invalid_code, limit_code):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise NotesError(invalid_code)
        if info.st_size > max_bytes:
            raise NotesError(limit_code)
        raw = source.read(max_bytes + 1)
        after = os.fstat(source.fileno())
        if len(raw) > max_bytes or after.st_size > max_bytes:
            raise NotesError(limit_code)
        # Reject an observation changed by a concurrent writer, before the
        # caller parses or commits it. Reading may legitimately change atime.
        if (info.st_size, info.st_mtime_ns, info.st_ctime_ns) != (
                after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise NotesError(invalid_code)
    return raw
