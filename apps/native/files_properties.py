"""Read-only, bounded file/folder metadata inspection on Linux."""
import os
import stat
import time
from datetime import datetime

MAX_ENTRIES = 5000
MAX_DEPTH = 32
MAX_SECONDS = 2.0
FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def property_identity(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns, info.st_uid, info.st_gid)


def _same_object(info, expected):
    return (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode)) == (
        expected[0], expected[1], stat.S_IFMT(expected[2]))


def inspect_entry(path, expected, cancel, *, limit=MAX_ENTRIES, max_depth=MAX_DEPTH):
    """Return metadata and a bounded best-effort directory aggregate.

    File content is never read. Directory totals count regular file paths,
    including hidden files and each hard link separately, not unique blocks.
    A partial result must never be presented as an exact recursive total.
    """
    if not isinstance(path, str) or not os.path.isabs(path) or '\0' in path:
        raise ValueError('invalid path')
    if type(limit) is not int or not 1 <= limit <= MAX_ENTRIES:
        raise ValueError('invalid entry limit')
    if type(max_depth) is not int or not 0 <= max_depth <= MAX_DEPTH:
        raise ValueError('invalid depth limit')

    def check_cancel():
        if cancel.is_set():
            raise RuntimeError('inspection cancelled')

    check_cancel()
    pinned = os.open(path, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        info = os.fstat(pinned)
        if property_identity(info) != expected:
            raise ValueError('entry changed')
        mode = info.st_mode
        if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
            raise ValueError('unsupported entry')
        folder = stat.S_ISDIR(mode)
        result = {'kind': 'directory' if folder else 'file', 'path': path,
                  'permissions': f'{stat.filemode(mode)} ({stat.S_IMODE(mode):04o})',
                  'uid': str(info.st_uid), 'gid': str(info.st_gid),
                  'modified': datetime.fromtimestamp(info.st_mtime).astimezone().isoformat(timespec='seconds'),
                  'files': 0, 'folders': 0, 'skipped': 0,
                  'limited': False, 'changed': False, 'partial': False}
        size, allocated = 0, 0
        if not folder:
            size, allocated = info.st_size, info.st_blocks * 512
            if property_identity(os.lstat(path)) != expected:
                raise ValueError('entry changed')
        else:
            seen = {(info.st_dev, info.st_ino)}
            visited = 0
            deadline = time.monotonic() + MAX_SECONDS

            def walk(fd, before, depth):
                nonlocal size, allocated, visited
                check_cancel()
                try:
                    with os.scandir(fd) as entries:
                        for item in entries:
                            check_cancel()
                            if visited >= limit or time.monotonic() >= deadline:
                                result['limited'] = True
                                return
                            visited += 1
                            try:
                                child = item.stat(follow_symlinks=False)
                                if child.st_dev != info.st_dev:
                                    result['skipped'] += 1
                                elif stat.S_ISREG(child.st_mode):
                                    result['files'] += 1
                                    size += child.st_size
                                    allocated += child.st_blocks * 512
                                elif stat.S_ISDIR(child.st_mode):
                                    result['folders'] += 1
                                    if depth >= max_depth:
                                        result['limited'] = True
                                        continue
                                    key = (child.st_dev, child.st_ino)
                                    if key in seen:
                                        result['skipped'] += 1
                                        continue
                                    sub = os.open(item.name, FLAGS, dir_fd=fd)
                                    try:
                                        if property_identity(os.fstat(sub)) != property_identity(child):
                                            result['changed'] = True
                                            result['skipped'] += 1
                                            continue
                                        seen.add(key)
                                        walk(sub, child, depth + 1)
                                    finally:
                                        os.close(sub)
                                else:
                                    result['skipped'] += 1
                            except OSError:
                                result['skipped'] += 1
                except OSError:
                    result['skipped'] += 1
                finally:
                    if property_identity(os.fstat(fd)) != property_identity(before):
                        result['changed'] = True

            try:
                root = os.open('.', FLAGS, dir_fd=pinned)
            except OSError:
                result['skipped'] += 1
            else:
                try:
                    if property_identity(os.fstat(root)) != expected:
                        raise ValueError('entry changed')
                    walk(root, info, 0)
                finally:
                    os.close(root)
            after = os.lstat(path)
            if not _same_object(after, expected):
                raise ValueError('entry replaced')
            if property_identity(after) != expected:
                result['changed'] = True
            result['partial'] = bool(result['skipped'] or result['limited'] or result['changed'])
        check_cancel()
        # Decimal strings avoid loss of precision when exposed through QML.
        result['sizeBytes'] = str(size)
        result['allocatedBytes'] = str(allocated)
        return result
    finally:
        os.close(pinned)
