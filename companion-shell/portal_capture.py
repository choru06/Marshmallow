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
        try:
            with os.fdopen(fd, 'rb', closefd=False) as stream:
                if source_signature(os.fstat(stream.fileno())) != source_signature(info):
                    raise ValueError('Screenshot changed before copy')
                yield stream, info
        finally:
            os.close(fd)
    finally:
        os.close(pinned)


def check_directory(destination, directory):
    if not os.path.samestat(os.fstat(directory), destination.lstat()):
        raise ValueError('Saved screenshot changed')


def remove_stage(directory, stage, fd):
    # A name check and unlink are not an atomic compare-and-swap. Refuse an
    # observed replacement; never follow a link or hunt for a moved file.
    try:
        current = os.stat(stage, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return False
    if not os.path.samestat(os.fstat(fd), current):
        return False
    os.unlink(stage, dir_fd=directory)
    return True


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
        missing = []
        parent = destination
        while not parent.exists():
            missing.append(parent)
            parent = parent.parent
        destination.mkdir(parents=True, exist_ok=True)
        # Pin the destination and stage under a non-PNG name. Readers never
        # see a partially copied screenshot under its final filename.
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
        directory = os.open(destination, flags)
        try:
            fd, name = tempfile.mkstemp(prefix=datetime.now().strftime('.marshmallow-%Y%m%d-%H%M%S-'),
                                        suffix='.tmp', dir=f'/proc/self/fd/{directory}')
            stage = Path(name).name
            target = destination.absolute() / (stage[1:-4] + '.png')
            try:
                published = False
                try:
                    with os.fdopen(fd, 'w+b', closefd=False) as output:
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
                        if source_signature(os.fstat(fd)) != source_signature(saved):
                            raise ValueError('Saved screenshot changed')
                        os.fchmod(fd, 0o600)
                        written = source_signature(os.fstat(fd))
                        validated = source_signature(saved)
                        if (written[:2] + written[3:7] != validated[:2] + validated[3:7]
                                or written[5] != info.st_size):
                            raise ValueError('Saved screenshot changed')
                        os.fsync(fd)
                        if cancelled():
                            raise PortalCancelled()
                    current = os.stat(stage, dir_fd=directory, follow_symlinks=False)
                    if (written != source_signature(current) or written != source_signature(os.fstat(fd))
                            or current.st_nlink != 1):
                        raise ValueError('Saved screenshot changed')
                    check_directory(destination, directory)
                    if cancelled():
                        raise PortalCancelled()
                    # Publish the verified inode, not a potentially replaced name.
                    os.link(f'/proc/self/fd/{fd}', target.name, dst_dir_fd=directory, follow_symlinks=True)
                    published = True
                finally:
                    try:
                        removed = remove_stage(directory, stage, fd)
                        if published:
                            linked = source_signature(os.fstat(fd))
                            # Linking/unlinking changes ctime and link count. Other
                            # metadata must still agree with the verified contents.
                            stable = linked[:4] + linked[5:7] == written[:4] + written[5:7]
                            if not removed or not stable or linked[4] != 1:
                                raise ValueError('Saved screenshot changed')
                    finally:
                        # Persist publication and stage removal together. Once
                        # published, never delete the complete file on failure.
                        if published:
                            os.fsync(directory)
                            for created in missing:
                                parent_fd = os.open(created.parent, flags)
                                try:
                                    os.fsync(parent_fd)
                                finally:
                                    os.close(parent_fd)
                check_directory(destination, directory)
                current = os.stat(target.name, dir_fd=directory, follow_symlinks=False)
                if source_signature(current) != linked or source_signature(os.fstat(fd)) != linked:
                    raise ValueError('Saved screenshot changed')
                return {'file': target.name, 'path': str(target), 'folder': str(destination), 'url': target.as_uri()}
            finally:
                os.close(fd)
        finally:
            os.close(directory)
