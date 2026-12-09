"""Runtime installation guard shared by application startup and the installer."""
import errno
import fcntl
import os
import stat
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def bundle_lock(base, *, exclusive):
    """Stable directory lock shared by installed apps and installer mutations."""
    fd = os.open(base, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        fcntl.flock(fd, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


@contextmanager
def installed_bundle_guard(root):
    root = Path(root)
    if root.parent.name == 'marshmallow-standalone':
        before = root.lstat()
        if not stat.S_ISDIR(before.st_mode):
            raise ValueError("installed bundle is not a directory")
        with bundle_lock(root.parent, exclusive=False):
            after = root.lstat()
            if not stat.S_ISDIR(after.st_mode) or (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino):
                raise BlockingIOError(errno.EAGAIN, "installed bundle changed during startup")
            yield
    else:
        yield
