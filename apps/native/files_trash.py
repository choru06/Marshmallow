"""Private, recoverable same-filesystem trash; no permanent-delete operation."""
import ctypes
import errno
import fcntl
import json
import os
import re
import stat
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

MAX_ITEMS = 512
MAX_META = 32768
ID = re.compile(r'[0-9a-f]{32}')
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def trash_path():
    value = os.environ.get('XDG_DATA_HOME', '')
    root = Path(value) if value and Path(value).is_absolute() else Path.home() / '.local/share'
    return root / 'marshmallow' / 'files-trash'


def identity(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def directory_identity(info):
    return (info.st_dev, info.st_ino)


def rename_noreplace(src, old, dst, new):
    libc = ctypes.CDLL(None, use_errno=True)
    try:
        rename = libc.renameat2
    except AttributeError:
        raise OSError(errno.ENOSYS, 'renameat2 unavailable') from None
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(src, os.fsencode(old), dst, os.fsencode(new), 1):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


def valid_path(path):
    return (type(path) is str and path.startswith('/') and not path.startswith('//')
            and os.path.normpath(path) == path and path != '/' and '\0' not in path
            and len(path.encode('utf-8')) <= 4096)


def make_directory(path):
    # Persist newly created directory entries before moving user data.
    if path.exists():
        return
    make_directory(path.parent)
    try:
        path.mkdir(mode=0o700)
    except FileExistsError:
        pass
    parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        os.fsync(parent)
    finally:
        os.close(parent)


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate metadata key')
        result[key] = value
    return result


def sync_all(*fds):
    success = True
    for fd in fds:
        try:
            os.fsync(fd)
        except OSError:
            success = False
    return success


class TrashStore:
    def __init__(self, path):
        self.path = Path(path)

    @contextmanager
    def _root(self, write=False):
        make_directory(self.path)
        fd = os.open(self.path, DIR_FLAGS)
        try:
            self._private_dir(fd)
            fcntl.flock(fd, (fcntl.LOCK_EX if write else fcntl.LOCK_SH) | fcntl.LOCK_NB)
            yield fd
        finally:
            os.close(fd)

    @staticmethod
    def _private_dir(fd):
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError('unsafe trash directory')

    @contextmanager
    def _item(self, root, key):
        if type(key) is not str or not ID.fullmatch(key):
            raise ValueError('invalid trash id')
        fd = os.open(key, DIR_FLAGS, dir_fd=root)
        try:
            self._private_dir(fd)
            yield fd
        finally:
            os.close(fd)

    def _names(self, root):
        with os.scandir(root) as entries:
            names = []
            for entry in entries:
                if len(names) >= MAX_ITEMS:
                    raise ValueError('trash capacity exceeded')
                names.append(entry.name)
        return names

    def _record(self, item, key):
        pinned = os.open('meta.json', os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=item)
        try:
            info = os.fstat(pinned)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_mode & 0o077 or info.st_nlink != 1 or info.st_size > MAX_META):
                raise ValueError('unsafe trash metadata')
            fd = os.open(f'/proc/self/fd/{pinned}', os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK)
            with os.fdopen(fd, 'rb') as stream:
                data = stream.read(MAX_META + 1)
        finally:
            os.close(pinned)
        if len(data) > MAX_META:
            raise ValueError('trash metadata too large')
        meta = json.loads(data, object_pairs_hook=unique_keys)
        if (type(meta) is not dict or set(meta) != {'v', 'path', 'parent', 'identity', 'time'}
                or type(meta['v']) is not int or meta['v'] != 1 or not valid_path(meta['path'])
                or type(meta['time']) is not int or not 0 <= meta['time'] <= 2**53 - 1):
            raise ValueError('invalid trash metadata')
        for field, length in [('parent', 2), ('identity', 6)]:
            if type(meta[field]) is not list or len(meta[field]) != length or any(type(n) is not int for n in meta[field]):
                raise ValueError('invalid identity')
        payload = os.stat('payload', dir_fd=item, follow_symlinks=False)
        if not stat.S_ISREG(payload.st_mode) or payload.st_nlink != 1 or identity(payload)[:5] != tuple(meta['identity'][:5]):
            raise ValueError('trash payload changed')
        return {'id': key, 'path': meta['path'], 'name': os.path.basename(meta['path']),
                'time': meta['time'], 'size': payload.st_size, 'identity': identity(payload),
                'parent': tuple(meta['parent'])}

    def list(self):
        rows, skipped = [], 0
        with self._root() as root:
            for key in self._names(root):
                try:
                    with self._item(root, key) as item:
                        rows.append(self._record(item, key))
                except (OSError, ValueError, RuntimeError):
                    skipped += 1
        rows.sort(key=lambda row: (-row['time'], row['id']))
        return rows, skipped

    def _outside(self, path):
        if os.path.commonpath((os.path.realpath(self.path), os.path.realpath(path))) == os.path.realpath(self.path):
            raise ValueError('trash storage is not a source or destination')

    def put(self, path, expected, expected_parent):
        if not valid_path(path):
            raise ValueError('invalid path')
        parent, name = os.path.split(path)
        self._outside(parent)
        with self._root(write=True) as root:
            if len(self._names(root)) >= MAX_ITEMS:
                raise ValueError('trash full')
            source = os.open(parent, DIR_FLAGS)
            try:
                if directory_identity(os.fstat(source)) != expected_parent:
                    raise ValueError('source directory changed')
                if os.fstat(root).st_dev != expected_parent[0]:
                    raise OSError(errno.EXDEV, 'different filesystem')
                info = os.stat(name, dir_fd=source, follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or identity(info) != expected:
                    raise ValueError('source changed')
                key = uuid.uuid4().hex
                os.mkdir(key, 0o700, dir_fd=root)
                moved = False
                try:
                    with self._item(root, key) as item:
                        meta = {'v': 1, 'path': path, 'parent': list(expected_parent),
                                'identity': list(expected), 'time': time.time_ns() // 1_000_000}
                        data = json.dumps(meta, ensure_ascii=False).encode('utf-8')
                        fd = os.open('meta.json', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=item)
                        with os.fdopen(fd, 'wb') as stream:
                            stream.write(data)
                            stream.flush()
                            os.fsync(stream.fileno())
                        # Persist the recovery record before moving any data.
                        os.fsync(item)
                        os.fsync(root)
                        ancestor = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
                        try:
                            os.fsync(ancestor)
                        finally:
                            os.close(ancestor)
                        if identity(os.stat(name, dir_fd=source, follow_symlinks=False)) != expected:
                            raise ValueError('source changed')
                        rename_noreplace(source, name, item, 'payload')
                        moved = True
                        return 'moved' if sync_all(item, source, root) else 'moved-unsynced'
                finally:
                    if not moved:
                        self._cleanup(root, key)
            finally:
                os.close(source)

    def _cleanup(self, root, key):
        # Never unlink payload. Only remove metadata from an empty record.
        try:
            with self._item(root, key) as item:
                try:
                    os.stat('payload', dir_fd=item, follow_symlinks=False)
                except FileNotFoundError:
                    pass
                else:
                    return
                try:
                    os.unlink('meta.json', dir_fd=item)
                except FileNotFoundError:
                    pass
                os.rmdir(key, dir_fd=root)
                os.fsync(root)
        except (OSError, ValueError):
            pass

    def restore(self, record):
        key = record['id']
        with self._root(write=True) as root:
            with self._item(root, key) as item:
                current = self._record(item, key)
                if current != record:
                    raise ValueError('trash entry changed')
                parent, name = os.path.split(current['path'])
                self._outside(parent)
                destination = os.open(parent, DIR_FLAGS)
                try:
                    if directory_identity(os.fstat(destination)) != current['parent']:
                        raise ValueError('original directory changed')
                    if identity(os.stat('payload', dir_fd=item, follow_symlinks=False)) != current['identity']:
                        raise ValueError('trash payload changed')
                    rename_noreplace(item, 'payload', destination, name)
                    synced = sync_all(destination, item, root)
                finally:
                    os.close(destination)
            if synced:
                self._cleanup(root, key)
            return 'restored' if synced else 'restored-unsynced'
