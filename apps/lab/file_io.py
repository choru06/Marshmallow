# SPDX-License-Identifier: MIT
"""Bounded reads for local regular files, including files replaced while open."""
from pathlib import Path
import os
import stat


def read_regular(path: Path, limit: int, *, follow_symlinks: bool = False) -> bytes:
    # Opening a FIFO must not block before we can inspect its type. fstat checks
    # the opened descriptor, rather than a path that could have been replaced.
    flags = os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC
    if not follow_symlinks:
        flags |= os.O_NOFOLLOW
    descriptor = os.open(path, flags)
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError("Expected a regular file within the size limit.")
        # The verified size is an allocation hint, not a new read limit.
        # Preserve the bounded read even for growing or size-zero files.
        data = stream.read(info.st_size + 1)
        if len(data) > info.st_size and len(data) <= limit:
            data += stream.read(limit + 1 - len(data))
        after = os.fstat(stream.fileno())
        if len(data) > limit or after.st_size > limit:
            raise ValueError("The file grew beyond the size limit while reading.")
        # A bounded read can still contain a mixture of old and new bytes.
        # Compare write metadata on the same descriptor; atime may change
        # simply because we read it. This is not an atomic snapshot.
        if (info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns) != (
                after.st_mode, after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise ValueError("The file changed while reading.")
    return data
