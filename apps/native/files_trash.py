"""Bounded home-trash storage for explicit, reversible regular-file operations."""
import ctypes
import errno
import os
import re
import stat
import uuid
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, unquote

MAX_SCAN = 5000
MAX_INFO = 16384
KEY = re.compile(r'mallow-[0-9a-f]{32}\Z')
FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def identity(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def directory_identity(info):
    return (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))


def rename_exclusive(src, name, dst, target):
    libc = ctypes.CDLL(None, use_errno=True)
    rename = getattr(libc, 'renameat2', None)
    if rename is None:
        raise OSError(errno.ENOSYS, 'exclusive rename unavailable')
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(src, os.fsencode(name), dst, os.fsencode(target), 1):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))


def canonical(path):
    path = os.fspath(path)
    if (not isinstance(path, str) or not path.startswith('/') or path.startswith('//')
            or os.path.normpath(path) != path or len(path.encode('utf-8')) > 4096
            or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in path)):
        raise ValueError('invalid absolute path')
    return Path(path)


@contextmanager
def directory(path, create_under=None):
    """Never follow symlinks in directory components."""
    path = canonical(path)
    fd = os.open('/', FLAGS)
    try:
        current = Path('/')
        for part in path.parts[1:]:
            if create_under is not None and (current == create_under or create_under in current.parents):
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(part, FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
            current = current / part
        yield fd
    finally:
        os.close(fd)


def private_child(parent, name, create):
    if create:
        try:
            os.mkdir(name, 0o700, dir_fd=parent)
        except FileExistsError:
            pass
    fd = os.open(name, FLAGS, dir_fd=parent)
    info = os.fstat(fd)
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        os.close(fd)
        raise ValueError('unsafe trash directory')
    return fd


def sync_dirs(*fds):
    ok = True
    for fd in fds:
        try:
            os.fsync(fd)
        except OSError:
            ok = False
    return ok


@dataclass(frozen=True)
class TrashEntry:
    key: str
    original: str
    deleted: str
    parent_id: tuple
    payload_id: tuple
    info_id: tuple


@dataclass(frozen=True)
class TrashList:
    entries: tuple
    limited: bool = False
    skipped: int = 0


class TrashStore:
    def __init__(self, home=None, data_home=None):
        self.home = canonical(Path.home() if home is None else home)
        if data_home is None:
            configured = os.environ.get('XDG_DATA_HOME', '')
            data_home = configured if os.path.isabs(configured) else self.home / '.local/share'
        self.data_home = canonical(data_home)
        if self.data_home == self.home or self.home not in self.data_home.parents:
            raise ValueError('only home-local data directory supported')
        self.root = self.data_home / 'Trash'

    def source_path(self, path):
        path = canonical(path)
        if self.home not in path.parents or path == self.root or self.root in path.parents:
            raise ValueError('outside supported home scope')
        return path

    @contextmanager
    def storage(self, create=False):
        with directory(self.data_home, create_under=self.home if create else None) as data, ExitStack() as stack:
            root = private_child(data, 'Trash', create)
            stack.callback(os.close, root)
            files = private_child(root, 'files', create)
            stack.callback(os.close, files)
            info = private_child(root, 'info', create)
            stack.callback(os.close, info)
            yield files, info

    def read_entry(self, files, info, key):
        if not isinstance(key, str) or not KEY.fullmatch(key):
            raise ValueError('unknown trash entry')
        name = key + '.trashinfo'
        pinned = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=info)
        try:
            meta = os.fstat(pinned)
            if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.getuid()
                    or meta.st_nlink != 1 or meta.st_mode & 0o077 or meta.st_size > MAX_INFO):
                raise ValueError('unsafe metadata')
            fd = os.open(f'/proc/self/fd/{pinned}', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
            with os.fdopen(fd, 'rb') as stream:
                data = stream.read(MAX_INFO + 1)
                if len(data) > MAX_INFO or identity(os.fstat(fd)) != identity(meta):
                    raise ValueError('metadata changed')
        finally:
            os.close(pinned)
        lines = data.decode('utf-8').splitlines()
        if (len(lines) != 4 or lines[0] != '[Trash Info]' or not lines[1].startswith('Path=')
                or not lines[2].startswith('DeletionDate=') or not lines[3].startswith('X-Marshmallow-Parent=')):
            raise ValueError('unsupported metadata')
        original = unquote(lines[1][5:], errors='strict')
        if quote(original, safe='/') != lines[1][5:]:
            raise ValueError('noncanonical metadata')
        self.source_path(original)
        deleted = lines[2][13:]
        if datetime.strptime(deleted, '%Y-%m-%dT%H:%M:%S').isoformat() != deleted:
            raise ValueError('invalid date')
        parent = lines[3].split('=', 1)[1].split(':')
        if len(parent) != 2 or any(not re.fullmatch(r'[0-9]{1,20}', v) for v in parent):
            raise ValueError('invalid parent identity')
        payload = os.stat(key, dir_fd=files, follow_symlinks=False)
        if not stat.S_ISREG(payload.st_mode) or payload.st_uid != os.getuid():
            raise ValueError('unsupported payload')
        return TrashEntry(key, original, deleted, (int(parent[0]), int(parent[1]), stat.S_IFDIR),
                          identity(payload), identity(meta))

    def entries(self):
        rows, skipped, limited = [], 0, False
        try:
            with self.storage() as (files, info), os.scandir(info) as entries:
                for index, item in enumerate(entries):
                    if index >= MAX_SCAN:
                        limited = True
                        break
                    if not item.name.endswith('.trashinfo') or not KEY.fullmatch(item.name[:-10]):
                        continue
                    try:
                        rows.append(self.read_entry(files, info, item.name[:-10]))
                    except (OSError, ValueError):
                        skipped += 1
        except FileNotFoundError:
            pass
        rows.sort(key=lambda row: (row.deleted, row.key), reverse=True)
        return TrashList(tuple(rows), limited, skipped)

    def trash(self, path, expected, parent_expected):
        source = self.source_path(path)
        with directory(source.parent) as parent, self.storage(create=True) as (files, info):
            original = os.stat(source.name, dir_fd=parent, follow_symlinks=False)
            if (not stat.S_ISREG(original.st_mode) or original.st_uid != os.getuid()
                    or identity(original) != expected or directory_identity(os.fstat(parent)) != parent_expected):
                raise ValueError('source changed or unsupported')
            if original.st_dev != os.fstat(files).st_dev:
                raise OSError(errno.EXDEV, 'cross-device trash unsupported')
            key = 'mallow-' + uuid.uuid4().hex
            record = key + '.trashinfo'
            data = ('[Trash Info]\nPath=' + quote(str(source), safe='/') + '\nDeletionDate='
                    + datetime.now().isoformat(timespec='seconds') + '\nX-Marshmallow-Parent='
                    + str(parent_expected[0]) + ':' + str(parent_expected[1]) + '\n').encode('utf-8')
            if len(data) > MAX_INFO:
                raise ValueError('metadata too large')
            fd = os.open(record, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                         0o600, dir_fd=info)
            committed = False
            try:
                with os.fdopen(fd, 'wb') as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.fsync(info)
                if (identity(os.stat(source.name, dir_fd=parent, follow_symlinks=False)) != expected
                        or directory_identity(os.lstat(source.parent)) != parent_expected):
                    raise ValueError('source changed')
                rename_exclusive(parent, source.name, files, key)
                committed = True
            finally:
                if not committed:
                    os.unlink(record, dir_fd=info)
                    sync_dirs(info)
            durable = sync_dirs(parent, files, info)
            return self.read_entry(files, info, key), durable

    def restore(self, entry):
        if not isinstance(entry, TrashEntry):
            raise ValueError('snapshot required')
        with self.storage() as (files, info):
            if self.read_entry(files, info, entry.key) != entry:
                raise ValueError('trash entry changed')
            target = self.source_path(entry.original)
            with directory(target.parent) as parent:
                if directory_identity(os.fstat(parent)) != entry.parent_id:
                    raise ValueError('original directory changed')
                if (self.read_entry(files, info, entry.key) != entry
                        or directory_identity(os.lstat(target.parent)) != entry.parent_id):
                    raise ValueError('restore target changed')
                rename_exclusive(files, entry.key, parent, target.name)
                durable = sync_dirs(parent, files)
                # Keep metadata if the restored rename was not durably synced.
                if not durable:
                    return False
                # Never remove metadata before the actual restore is committed.
                try:
                    record = entry.key + '.trashinfo'
                    if identity(os.stat(record, dir_fd=info, follow_symlinks=False)) != entry.info_id:
                        return False
                    os.unlink(record, dir_fd=info)
                except OSError:
                    return False
                return sync_dirs(info)
