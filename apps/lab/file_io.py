# SPDX-License-Identifier: MIT
"""Bounded reads for local regular files, including files replaced while open."""
import errno
from pathlib import Path
import os
import stat


def _stamp(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def read_regular(path: Path, limit: int, *, follow_symlinks: bool = False) -> bytes:
    # Pin first: even a nonblocking read-open can activate a special device.
    flags = os.O_PATH | os.O_CLOEXEC
    if not follow_symlinks:
        flags |= os.O_NOFOLLOW
    pinned = os.open(path, flags)
    try:
        info = os.fstat(pinned)
        if stat.S_ISLNK(info.st_mode):
            raise OSError(errno.ELOOP, "Symbolic link not permitted", path)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError("Expected a regular file within the size limit.")
        # Reopen only the verified inode, without resolving the selected name
        # again. Retain explicit FD ownership even if fdopen fails.
        descriptor = os.open(f'/proc/self/fd/{pinned}', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            with os.fdopen(descriptor, "rb", closefd=False) as stream:
                # The verified size is an allocation hint, not a new read limit.
                # Preserve the bounded read even for growing or size-zero files.
                data = stream.read(info.st_size + 1)
                if len(data) > info.st_size and len(data) <= limit:
                    data += stream.read(limit + 1 - len(data))
                after = os.fstat(stream.fileno())
                if len(data) > limit or after.st_size > limit:
                    raise ValueError("The file grew beyond the size limit while reading.")
                # Ignore atime; reading may change it. This is not a snapshot.
                if _stamp(info) != _stamp(after):
                    raise ValueError("The file changed while reading.")
                # Renaming an ancestor can replace the selected path without
                # altering the pinned file's metadata.
                current = os.stat(path, follow_symlinks=follow_symlinks)
                if current.st_size > limit:
                    raise ValueError("The file grew beyond the size limit while reading.")
                if _stamp(info) != _stamp(current):
                    raise ValueError("The file changed while reading.")
        finally:
            os.close(descriptor)
    except FileNotFoundError as error:
        # Only an initially absent path is eligible for the caller's empty
        # state fallback. Missing procfd or a vanished path is a failed read.
        raise ValueError("The file changed or became unavailable while reading.") from error
    finally:
        os.close(pinned)
    return data
