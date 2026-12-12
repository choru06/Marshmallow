"""Private file trash with recovery metadata persisted before exclusive rename."""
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

from .files_mutations import (
    directory_identity, entry_identity, open_directory, verify_published_entry,
)

MAX_ITEMS = 512
MAX_META = 32768
ID = re.compile(r'[0-9a-f]{32}')
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
PIN_FLAGS = os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC


def trash_path():
    value = os.environ.get('XDG_DATA_HOME', '')
    root = Path(value) if os.path.isabs(value) else Path.home() / '.local/share'
    return root / 'marshmallow' / 'files-trash'


def rename_noreplace(src, old, dst, new):
    rename = getattr(ctypes.CDLL(None, use_errno=True), 'renameat2', None)
    if rename is None:
        raise OSError(errno.ENOSYS, 'exclusive rename unavailable')
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(src, os.fsencode(old), dst, os.fsencode(new), 1):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


def valid_path(path):
    return (type(path) is str and path.startswith('/') and not path.startswith('//')
            and path != '/' and '\0' not in path and os.path.normpath(path) == path
            and len(path.encode('utf-8')) <= 4096)


def private_directory(fd):
    info = os.fstat(fd)
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError('unsafe trash directory')


def open_root(path, create):
    if not valid_path(str(path)):
        raise ValueError('invalid trash root')
    fd = os.open('/', DIR_FLAGS)
    try:
        components = path.parts[1:]
        for index, part in enumerate(components):
            if create:
                created = False
                try:
                    os.mkdir(part, mode=0o700, dir_fd=fd)
                    created = True
                except FileExistsError:
                    pass
                if created or index == len(components) - 1:
                    os.fsync(fd)
            child = os.open(part, DIR_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
        private_directory(fd)
        return fd
    except BaseException:
        os.close(fd)
        raise


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate trash metadata key')
        result[key] = value
    return result


def single_owned_file(info):
    return stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1


def sync_all(*fds):
    success = True
    for fd in fds:
        try:
            os.fsync(fd)
        except OSError:
            success = False
    return success


@contextmanager
def pin_entry(directory, name, expected):
    fd = os.open(name, PIN_FLAGS, dir_fd=directory)
    try:
        info = os.fstat(fd)
        if not single_owned_file(info) or entry_identity(info) != expected:
            raise ValueError('trash source changed or unsupported')
        yield fd
    finally:
        os.close(fd)


def move_receipt(pinned, expected):
    # Rename changes ctime. Capture the full post-rename identity before
    # potentially slow directory syncs; a failure is an uncertain commit.
    try:
        info = os.fstat(pinned)
    except OSError:
        return None
    actual = entry_identity(info)
    return actual if single_owned_file(info) and actual[:-1] == expected[:-1] else None


def verify_moved(pinned, receipt, dst, path, name):
    info = os.fstat(pinned)
    if receipt is None or not single_owned_file(info) or entry_identity(info) != receipt:
        raise ValueError('moved file changed')
    verify_published_entry(dst, path, directory_identity(os.fstat(dst)), name, receipt)


def read_metadata(directory, name, limit):
    """Read the pinned private regular record, with explicit FD ownership."""
    pinned = os.open(name, PIN_FLAGS, dir_fd=directory)
    try:
        info = os.fstat(pinned)
        expected = entry_identity(info)
        if not single_owned_file(info) or info.st_mode & 0o077 or not 0 <= info.st_size <= limit:
            raise ValueError('unsafe trash metadata')
        fd = os.open(f'/proc/self/fd/{pinned}', os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK)
        try:
            if entry_identity(os.fstat(fd)) != expected:
                raise ValueError('trash metadata changed')
            with os.fdopen(fd, 'rb', closefd=False) as stream:
                data = stream.read(info.st_size + 1)
            if (len(data) != info.st_size or entry_identity(os.fstat(fd)) != expected
                    or entry_identity(os.stat(name, dir_fd=directory, follow_symlinks=False)) != expected):
                raise ValueError('trash metadata changed')
            return data, expected
        finally:
            os.close(fd)
    finally:
        os.close(pinned)


def write_metadata(fd, data, discard):
    """Own the reserved fd even if its stream fails before writing metadata."""
    meta_id = None
    try:
        with os.fdopen(fd, 'wb', closefd=False) as stream:
            stream.write(data)
            stream.flush()
            meta_id = entry_identity(os.fstat(fd))
            os.fsync(fd)
        return meta_id
    except (OSError, ValueError, MemoryError):
        # A partial write changes the inode's size and timestamps. Obtain its
        # receipt while it is still pinned, but do not refresh a receipt that
        # was already observed before fsync. The store checks the name and
        # absence of a payload before discarding this failed reservation.
        if meta_id is None:
            try:
                info = os.fstat(fd)
                if single_owned_file(info) and not info.st_mode & 0o077:
                    meta_id = entry_identity(info)
            except OSError:
                pass
        if meta_id is not None:
            discard(meta_id)
        raise
    finally:
        os.close(fd)


def check_storage_directory(fd, path):
    """A missing observed directory is a change, not an empty store."""
    try:
        private_directory(fd)
        if os.path.realpath(path) != str(path) or directory_identity(os.lstat(path)) != directory_identity(os.fstat(fd)):
            raise ValueError('trash directory changed')
    except FileNotFoundError as error:
        raise ValueError('trash directory changed') from error


class TrashStore:
    def __init__(self, path):
        self.path = Path(path)

    @contextmanager
    def _root(self, *, write=False, create=False):
        fd = open_root(self.path, create)
        try:
            fcntl.flock(fd, (fcntl.LOCK_EX if write else fcntl.LOCK_SH) | fcntl.LOCK_NB)
            yield fd
        finally:
            os.close(fd)

    @contextmanager
    def _item(self, root, key):
        if type(key) is not str or not ID.fullmatch(key):
            raise ValueError('invalid trash id')
        fd = os.open(key, DIR_FLAGS, dir_fd=root)
        try:
            private_directory(fd)
            yield fd
        finally:
            os.close(fd)

    @staticmethod
    def _names(root):
        with os.scandir(root) as entries:
            result = []
            for entry in entries:
                if len(result) == MAX_ITEMS:
                    raise ValueError('trash capacity exceeded')
                result.append(entry.name)
        return result

    def _parent(self, path):
        if not valid_path(path):
            raise ValueError('invalid trash path')
        parent, name = os.path.split(path)
        if os.path.realpath(parent) != parent or Path(parent).is_relative_to(self.path):
            raise ValueError('trash path is not an original location')
        return parent, name

    def _record(self, item, key):
        data, meta_id = read_metadata(item, 'meta.json', MAX_META)
        meta = json.loads(data, object_pairs_hook=unique_keys)
        if (type(meta) is not dict or set(meta) != {'v', 'path', 'parent', 'identity', 'time'}
                or type(meta['v']) is not int or meta['v'] != 1 or not valid_path(meta['path'])
                or type(meta['time']) is not int or not 0 <= meta['time'] <= 2**53 - 1):
            raise ValueError('invalid trash metadata')
        for field, length in (('parent', 3), ('identity', 6)):
            values = meta[field]
            if type(values) is not list or len(values) != length or any(type(v) is not int for v in values):
                raise ValueError('invalid trash identity')
        if meta['parent'][2] != stat.S_IFDIR or meta['parent'][0] != meta['identity'][0]:
            raise ValueError('invalid original directory')
        payload = os.stat('payload', dir_fd=item, follow_symlinks=False)
        payload_id = entry_identity(payload)
        if not single_owned_file(payload) or payload_id[:-1] != tuple(meta['identity'][:-1]):
            raise ValueError('trash payload changed')
        return {'id': key, 'path': meta['path'], 'name': os.path.basename(meta['path']),
                'time': meta['time'], 'size': payload.st_size, 'identity': payload_id,
                'parent': tuple(meta['parent']), 'metadata': meta_id,
                'item': directory_identity(os.fstat(item))}

    def list(self):
        rows, skipped = [], 0
        try:
            with self._root() as root:
                check_storage_directory(root, self.path)
                for key in self._names(root):
                    try:
                        with self._item(root, key) as item:
                            row = self._record(item, key)
                            private_directory(item)
                            if directory_identity(os.stat(key, dir_fd=root, follow_symlinks=False)) != row['item']:
                                raise ValueError('trash item changed')
                            rows.append(row)
                    except (OSError, ValueError, RecursionError):
                        skipped += 1
                check_storage_directory(root, self.path)
        except FileNotFoundError:
            return [], 0
        rows.sort(key=lambda row: (-row['time'], row['id']))
        return rows, skipped

    @staticmethod
    def _remove_empty(root, item, key, meta_id):
        # Never unlink a payload or remove a different item's recovery record.
        try:
            if directory_identity(os.stat(key, dir_fd=root, follow_symlinks=False)) != directory_identity(os.fstat(item)):
                return False
            with os.scandir(item) as entries:
                first = next(entries, None)
                if meta_id is None:
                    # Metadata creation failed before a descriptor was returned.
                    # Only an empty, still-owned reservation can be removed.
                    if first is not None:
                        return False
                elif first is None or first.name != 'meta.json' or next(entries, None) is not None:
                    return False
            if meta_id is not None:
                if entry_identity(os.stat('meta.json', dir_fd=item, follow_symlinks=False)) != meta_id:
                    return False
                os.unlink('meta.json', dir_fd=item)
            if directory_identity(os.stat(key, dir_fd=root, follow_symlinks=False)) != directory_identity(os.fstat(item)):
                return False
            os.rmdir(key, dir_fd=root)
            return sync_all(root)
        except OSError:
            return False

    def put(self, path, expected, expected_parent):
        parent, name = self._parent(path)
        with (open_directory(parent, expected_parent) as source,
              pin_entry(source, name, expected) as pinned,
              self._root(write=True, create=True) as root):
            if os.fstat(root).st_dev != expected_parent[0]:
                raise OSError(errno.EXDEV, 'different filesystems')
            if len(self._names(root)) == MAX_ITEMS:
                raise ValueError('trash full')
            key = uuid.uuid4().hex
            os.mkdir(key, 0o700, dir_fd=root)
            item_path = str(self.path / key)
            with self._item(root, key) as item:
                meta = {'v': 1, 'path': path, 'parent': list(expected_parent),
                        'identity': list(expected), 'time': time.time_ns() // 1_000_000}
                data = json.dumps(meta, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
                meta_id = None
                try:
                    fd = os.open('meta.json', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                                 0o600, dir_fd=item)
                    meta_id = write_metadata(fd, data,
                                             lambda receipt: self._remove_empty(root, item, key, receipt))
                    # Recovery information becomes durable before the payload moves.
                    os.fsync(item)
                    os.fsync(root)
                    verify_published_entry(item, item_path, directory_identity(os.fstat(item)), 'meta.json', meta_id)
                    verify_published_entry(source, parent, expected_parent, name, expected)
                    rename_noreplace(source, name, item, 'payload')
                except (OSError, ValueError):
                    self._remove_empty(root, item, key, meta_id)
                    raise
                receipt = move_receipt(pinned, expected)
                synced = sync_all(item, root, source)
                try:
                    check_storage_directory(root, self.path)
                    private_directory(item)
                    verify_moved(pinned, receipt, item, item_path, 'payload')
                    verify_published_entry(item, item_path, directory_identity(os.fstat(item)), 'meta.json', meta_id)
                    if directory_identity(os.lstat(parent)) != expected_parent:
                        raise ValueError('original directory moved')
                except (OSError, ValueError):
                    return 'moved-unconfirmed'
                return 'moved' if synced else 'moved-unsynced'

    def restore(self, record):
        key = record['id']
        with self._root(write=True) as root, self._item(root, key) as item:
            current = self._record(item, key)
            if current != record:
                raise ValueError('trash entry changed')
            parent, name = self._parent(current['path'])
            expected_parent = current['parent']
            expected = current['identity']
            item_path = str(self.path / key)
            with open_directory(parent, expected_parent) as dst, pin_entry(item, 'payload', expected) as pinned:
                verify_published_entry(item, item_path, current['item'], 'meta.json', current['metadata'])
                if directory_identity(os.lstat(parent)) != expected_parent:
                    raise ValueError('original directory changed')
                verify_published_entry(item, item_path, current['item'], 'payload', expected)
                rename_noreplace(item, 'payload', dst, name)
                receipt = move_receipt(pinned, expected)
                synced = sync_all(dst, item, root)
                try:
                    verify_moved(pinned, receipt, dst, parent, name)
                    if directory_identity(os.lstat(item_path)) != current['item']:
                        raise ValueError('trash directory moved')
                except (OSError, ValueError):
                    return 'restored-unconfirmed'
                if not synced:
                    return 'restored-unsynced'
                removed = self._remove_empty(root, item, key, current['metadata'])
                # Cleanup sync is another potentially slow boundary. Keep the
                # destination and payload pinned until the final observation.
                try:
                    check_storage_directory(root, self.path)
                    verify_moved(pinned, receipt, dst, parent, name)
                    if removed:
                        try:
                            os.stat(key, dir_fd=root, follow_symlinks=False)
                        except FileNotFoundError:
                            pass
                        else:
                            raise ValueError('trash name reused')
                except (OSError, ValueError):
                    return 'restored-unconfirmed'
                return 'restored' if removed else 'restored-unsynced'
