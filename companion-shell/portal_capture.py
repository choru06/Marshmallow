# SPDX-License-Identifier: MIT
"""Copy an explicitly selected portal screenshot into our private result format."""
from contextlib import contextmanager
from datetime import datetime
import os
from pathlib import Path
import stat
import tempfile

from portal_picker import PortalCancelled, portal_screenshot

MAX_SCREENSHOT_BYTES = 256 * 1024 * 1024


def source_signature(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


@contextmanager
def open_source(source):
    # As in native file previews, pin the inode before opening its contents.
    pinned = os.open(source, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        info = os.fstat(pinned)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                or not 0 < info.st_size <= MAX_SCREENSHOT_BYTES):
            raise ValueError('Invalid portal screenshot')
        fd = os.open(f'/proc/self/fd/{pinned}', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(fd, 'rb') as stream:
            if source_signature(os.fstat(stream.fileno())) != source_signature(info):
                raise ValueError('Screenshot changed before copy')
            yield stream, info
    finally:
        os.close(pinned)


def save_screenshot(folder, validate, cancelled):
    if cancelled():
        raise PortalCancelled()
    source = portal_screenshot(cancelled)
    if cancelled():
        raise PortalCancelled()
    # The portal owns its result. Never modify or unlink that path.
    with open_source(source) as (stream, info):
        validate(stream.fileno())
        if cancelled():
            raise PortalCancelled()
        destination = folder()
        destination.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=datetime.now().strftime('marshmallow-%Y%m%d-%H%M%S-'),
                                    suffix='.png', dir=destination)
        target = Path(name)
        keep = False
        try:
            with os.fdopen(fd, 'w+b') as output:
                remaining = info.st_size
                while remaining:
                    if cancelled():
                        raise PortalCancelled()
                    block = stream.read(min(remaining, 1024 * 1024))
                    if not block:
                        raise ValueError('Screenshot changed during copy')
                    output.write(block)
                    remaining -= len(block)
                after = os.fstat(stream.fileno())
                if source_signature(after) != source_signature(info):
                    raise ValueError('Screenshot changed during copy')
                output.flush()
                saved = validate(output.fileno())
                os.fchmod(output.fileno(), 0o600)
                current = target.lstat()
                if (current.st_dev, current.st_ino) != (saved.st_dev, saved.st_ino) or current.st_nlink != 1:
                    raise ValueError('Saved screenshot changed')
                if cancelled():
                    raise PortalCancelled()
            keep = True
            return {'file': target.name, 'path': str(target), 'folder': str(destination), 'url': target.as_uri()}
        finally:
            if not keep:
                target.unlink(missing_ok=True)
