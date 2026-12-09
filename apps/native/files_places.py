"""Small, private, atomic bookmark store for the native file browser (Linux)."""
import errno
import fcntl
import json
import os
import re
import stat
import uuid
from contextlib import contextmanager
from pathlib import Path

MAX_FAVORITES = 32
MAX_BYTES = 1024 * 1024


def places_path():
    value = os.environ.get('XDG_CONFIG_HOME', '')
    root = Path(value) if value and Path(value).is_absolute() else Path.home() / '.config'
    return root / 'marshmallow' / 'files' / 'favorites.json'


def validate_path(path):
    if (type(path) is not str or not path.startswith('/') or path.startswith('//')
            or '\0' in path or os.path.normpath(path) != path
            or len(path.encode('utf-8')) > 4096):
        raise ValueError('invalid favorite path')
    return path


def _unique_object(pairs):
    # Match the notes backup reader: never silently discard ambiguous fields.
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate favorites key')
        result[key] = value
    return result


_STRUCTURE = re.compile(r'["{}\[\],:]')


def _check_structure(text):
    # A valid file contains one object with two fields and one flat array.
    # Count only syntax outside strings before json.loads allocates containers.
    budget = 2 * MAX_FAVORITES + 8
    stack = []
    position = 0
    decoder = json.JSONDecoder()
    while match := _STRUCTURE.search(text, position):
        token = match.group()
        position = match.end()
        budget -= 1
        if budget < 0:
            raise ValueError('favorites structure limit')
        if token == '"':
            value, position = decoder.raw_decode(text, match.start())
            if len(value) > 4096:
                raise ValueError('invalid favorite path')
        elif token in ('{', '['):
            if len(stack) >= 2 or token != ('{', '[')[len(stack)]:
                raise ValueError('unsupported favorites')
            stack.append(token)
        elif token in ('}', ']'):
            if not stack or stack.pop() != ('{' if token == '}' else '['):
                raise ValueError('unsupported favorites')
    if stack:
        raise ValueError('unsupported favorites')


def _stamp(info):
    # Reading can change atime; compare only identity and write metadata.
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid,
            info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


class PlacesStore:
    def __init__(self, path):
        self.path = Path(path)

    @contextmanager
    def _directory(self, write=False):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            info = os.fstat(fd)
            if info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise ValueError('unsafe favorites directory')
            fcntl.flock(fd, (fcntl.LOCK_EX if write else fcntl.LOCK_SH) | fcntl.LOCK_NB)
            yield fd
        finally:
            os.close(fd)

    def _check_directory(self, directory):
        # A locked descriptor can survive a rename. Never report a result
        # for a different directory than the current configuration path.
        current = self.path.parent.lstat()
        pinned = os.fstat(directory)
        if (not stat.S_ISDIR(current.st_mode) or not os.path.samestat(current, pinned)
                or current.st_uid != os.getuid() or current.st_mode & 0o077):
            raise ValueError('favorites directory changed')

    def _current_stamp(self, directory, name=None):
        try:
            return _stamp(os.stat(self.path.name if name is None else name,
                                  dir_fd=directory, follow_symlinks=False))
        except FileNotFoundError:
            return None

    def _read(self, directory):
        try:
            pinned = os.open(self.path.name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC,
                             dir_fd=directory)
        except FileNotFoundError:
            return [], None
        try:
            info = os.fstat(pinned)
            if stat.S_ISLNK(info.st_mode):
                raise OSError(errno.ELOOP, os.strerror(errno.ELOOP), self.path)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_mode & 0o077 or info.st_nlink != 1 or info.st_size > MAX_BYTES):
                raise ValueError('unsafe favorites file')
            stamp = _stamp(info)
            # Open only the verified inode for content. Never open a FIFO,
            # device or replacement pathname just to discover its type.
            if self._current_stamp(directory) != stamp:
                raise ValueError('favorites changed during read')
            fd = os.open(f'/proc/self/fd/{pinned}', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
            try:
                with os.fdopen(fd, 'rb', closefd=False) as file:
                    if _stamp(os.fstat(fd)) != stamp:
                        raise ValueError('favorites changed during read')
                    # Use the verified size as an allocation hint, not a new limit.
                    data = file.read(info.st_size + 1)
                    if len(data) > info.st_size and len(data) <= MAX_BYTES:
                        data += file.read(MAX_BYTES + 1 - len(data))
                    if _stamp(os.fstat(fd)) != stamp or self._current_stamp(directory) != stamp:
                        raise ValueError('favorites changed during read')
            finally:
                os.close(fd)
        finally:
            os.close(pinned)
        if len(data) > MAX_BYTES:
            raise ValueError('favorites limit')
        text = data.decode('utf-8')
        del data
        _check_structure(text)
        value = json.loads(text, object_pairs_hook=_unique_object)
        if (type(value) is not dict or set(value) != {'version', 'paths'}
                or type(value['version']) is not int or value['version'] != 1
                or type(value['paths']) is not list or len(value['paths']) > MAX_FAVORITES):
            raise ValueError('unsupported favorites')
        paths = [validate_path(path) for path in value['paths']]
        if len(set(paths)) != len(paths):
            raise ValueError('duplicate favorites')
        return paths, stamp

    def list(self):
        with self._directory() as directory:
            paths, stamp = self._read(directory)
            self._check_directory(directory)
            if self._current_stamp(directory) != stamp:
                raise ValueError('favorites changed during read')
            return paths

    def set(self, path, present):
        validate_path(path)
        if type(present) is not bool:
            raise ValueError('invalid favorite state')
        with self._directory(write=True) as directory:
            paths, stamp = self._read(directory)
            self._check_directory(directory)
            if (path in paths) == present:
                if self._current_stamp(directory) != stamp:
                    raise ValueError('favorites changed during read')
                return paths
            if present:
                if len(paths) >= MAX_FAVORITES:
                    raise ValueError('favorites limit')
                paths.append(path)
            else:
                paths.remove(path)
            data = json.dumps({'version': 1, 'paths': paths}, ensure_ascii=False).encode('utf-8')
            temporary = '.favorites-' + uuid.uuid4().hex
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                         0o600, dir_fd=directory)
            committed = False
            cleanup_error = None
            try:
                try:
                    with os.fdopen(fd, 'wb', closefd=False) as file:
                        file.write(data)
                        file.flush()
                        written = _stamp(os.fstat(fd))
                        os.fsync(file.fileno())
                    self._check_directory(directory)
                    if (_stamp(os.fstat(fd)) != written
                            or self._current_stamp(directory, temporary) != written):
                        raise ValueError('favorites staging changed before save')
                    if stamp is None:
                        # First publication must not replace a newly created file.
                        # Link the verified inode, not a second lookup of the staging name.
                        os.link(f'/proc/self/fd/{fd}', self.path.name, dst_dir_fd=directory,
                                follow_symlinks=True)
                    else:
                        # Other Marshmallow windows honor the lock. Refuse an
                        # observed external edit rather than overwrite its content.
                        # This is not an atomic compare-and-swap against outsiders.
                        if self._current_stamp(directory) != stamp:
                            raise ValueError('favorites changed before save')
                        os.replace(temporary, self.path.name, src_dir_fd=directory, dst_dir_fd=directory)
                    committed = True
                finally:
                    # A replacement at the staging name belongs to someone else.
                    try:
                        current = self._current_stamp(directory, temporary)
                        if current is not None:
                            if current[:2] != _stamp(os.fstat(fd))[:2]:
                                raise ValueError('favorites staging replaced')
                            os.unlink(temporary, dir_fd=directory)
                    except (OSError, ValueError) as exc:
                        if not committed:
                            raise
                        cleanup_error = exc
                # Link/rename and cleanup may change ctime and link count. The
                # written inode, mode, owner, size and mtime must remain intact.
                published = _stamp(os.fstat(fd))
                # Even if a completed publication needs inspection, attempt durability.
                os.fsync(directory)
                if (cleanup_error is not None or published[:4] != written[:4] or published[4] != 1
                        or published[5:7] != written[5:7]
                        or self._current_stamp(directory) != published):
                    raise ValueError('favorites publication changed')
                self._check_directory(directory)
                if (_stamp(os.fstat(fd)) != published
                        or self._current_stamp(directory) != published):
                    raise ValueError('favorites publication changed during sync')
            finally:
                os.close(fd)
            return paths
