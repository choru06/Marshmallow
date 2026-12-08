# SPDX-License-Identifier: MIT
"""Best-effort filesystem identity checks, not a trust or race-free guarantee."""
import os
from pathlib import Path
import stat


def file_stamp(info):
    if not stat.S_ISREG(info.st_mode):
        raise OSError("not a regular file")
    return (info.st_dev, info.st_ino, info.st_uid, info.st_mode,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def fingerprint(path, directory=False):
    canonical = str(Path(path).resolve(strict=True))
    info = os.stat(canonical)
    if directory:
        if not stat.S_ISDIR(info.st_mode):
            raise OSError("not a directory")
        return (canonical, info.st_dev, info.st_ino, info.st_uid, info.st_mode)
    return (canonical, *file_stamp(info))


def optional_fingerprint(path, directory=False):
    try:
        return fingerprint(path, directory)
    except (OSError, RuntimeError, ValueError):
        return None
