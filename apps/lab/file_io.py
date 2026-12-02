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
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("The file grew beyond the size limit while reading.")
    return data
