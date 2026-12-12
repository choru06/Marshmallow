"""Opt-in freedesktop home trash for files moved by Marshmallow."""
import errno
import fcntl
import os
import re
import stat
import uuid
from contextlib import ExitStack, contextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, unquote

from .files_mutations import directory_identity, entry_identity, open_directory, verify_published_entry
from .files_trash import (
    DIR_FLAGS, MAX_ITEMS, open_root, pin_entry, private_directory,
    rename_noreplace, single_owned_file, sync_all, trash_path, valid_path, verify_moved, move_receipt,
    read_metadata, write_metadata, check_storage_directory,
)

MAX_SCAN = 5000
MAX_INFO = 16384
MAX_RESERVATIONS = 8
KEY = re.compile(r'mallow-[0-9a-f]{32}')
INFO_SUFFIX = '.trashinfo'
INFO_KEYS = frozenset(('Path', 'DeletionDate', 'X-Marshmallow-Parent', 'X-Marshmallow-Identity'))


def _exists(directory, name):
    try:
        os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return False
    return True


def _identity_field(value, length):
    fields = value.split(':')
    if len(fields) != length or any(not re.fullmatch(r'-?[0-9]{1,20}', part) for part in fields):
        raise ValueError('invalid trash identity')
    return tuple(map(int, fields))


def _info_fields(data):
    lines = data.decode('utf-8').splitlines()
    if not lines or lines[0] != '[Trash Info]':
        raise ValueError('invalid trash information')
    fields = {}
    for line in lines[1:]:
        key, sep, value = line.partition('=')
        if sep and key in INFO_KEYS:
            if key in fields:
                raise ValueError('duplicate trash information')
            fields[key] = value
    if fields.keys() != INFO_KEYS:
        raise ValueError('unrecognized Marshmallow trash record')
    return fields


class StandardTrashStore:
    """An explicitly selected peer to the private TrashStore, with no migration."""

    def __init__(self, home=None, data_home=None):
        self.home = Path.home() if home is None else Path(home)
        if data_home is None:
            configured = os.environ.get('XDG_DATA_HOME', '')
            data_home = configured if os.path.isabs(configured) else self.home / '.local/share'
        data = Path(data_home)
        if not valid_path(str(self.home)) or not valid_path(str(data)) or self.home not in data.parents:
            raise ValueError('home-local data directory required')
        self.path = data / 'Trash'
        self._private_roots = (data / 'marshmallow/files-trash', trash_path())

    def source_path(self, value):
        """Validate path scope without approving the file or opening a directory."""
        if not valid_path(value):
            raise ValueError('invalid original path')
        path = Path(value)
        if (self.home not in path.parents or path.is_relative_to(self.path)
                or any(path.is_relative_to(private) for private in self._private_roots)):
            raise ValueError('outside supported home paths')
        return path

    @staticmethod
    def _child(root, name, create):
        if create:
            try:
                os.mkdir(name, 0o700, dir_fd=root)
            except FileExistsError:
                pass
        fd = os.open(name, DIR_FLAGS, dir_fd=root)
        try:
            private_directory(fd)
            return fd
        except BaseException:
            os.close(fd)
            raise

    @contextmanager
    def _storage(self, *, write=False, create=False):
        with ExitStack() as stack:
            root = open_root(self.path, create)
            stack.callback(os.close, root)
            fcntl.flock(root, (fcntl.LOCK_EX if write else fcntl.LOCK_SH) | fcntl.LOCK_NB)
            info = self._child(root, 'info', create)
            stack.callback(os.close, info)
            files = self._child(root, 'files', create)
            stack.callback(os.close, files)
            if create:
                os.fsync(root)
            self._check_storage(root, files, info)
            yield root, files, info

    def _check_storage(self, root, files, info):
        for fd, path in ((root, self.path), (files, self.path / 'files'), (info, self.path / 'info')):
            check_storage_directory(fd, path)

    @staticmethod
    def _names(info, *, reserve=0):
        keys = []
        with os.scandir(info) as entries:
            for index, entry in enumerate(entries):
                if index >= MAX_SCAN - reserve:
                    raise ValueError('home trash scan limit exceeded')
                if entry.name.endswith(INFO_SUFFIX):
                    key = entry.name[:-len(INFO_SUFFIX)]
                    if KEY.fullmatch(key):
                        keys.append(key)
        return keys

    def _record(self, files, info, key):
        name = key + INFO_SUFFIX
        data, meta_id = read_metadata(info, name, MAX_INFO)

        fields = _info_fields(data)
        path = unquote(fields['Path'], errors='strict')
        if quote(path, safe='/') != fields['Path']:
            raise ValueError('noncanonical trash path')
        original = self.source_path(path)
        deleted = datetime.fromisoformat(fields['DeletionDate'])
        if deleted.tzinfo is not None or deleted.isoformat(timespec='seconds') != fields['DeletionDate']:
            raise ValueError('invalid deletion date')
        parent = _identity_field(fields['X-Marshmallow-Parent'], 3)
        expected = _identity_field(fields['X-Marshmallow-Identity'], 5)
        if parent[2] != stat.S_IFDIR or parent[0] != expected[0]:
            raise ValueError('invalid original directory identity')
        payload = os.stat(key, dir_fd=files, follow_symlinks=False)
        actual = entry_identity(payload)
        if not single_owned_file(payload) or actual[:-1] != expected:
            raise ValueError('trash payload changed')
        return {'backend': 'standard', 'id': key, 'path': path, 'name': original.name,
                'size': payload.st_size, 'time': int(deleted.timestamp() * 1000),
                'identity': actual, 'parent': parent, 'metadata': meta_id}

    def list(self):
        rows, skipped = [], 0
        try:
            with self._storage() as (root, files, info):
                for key in self._names(info):
                    try:
                        rows.append(self._record(files, info, key))
                    except (OSError, ValueError, OverflowError):
                        skipped += 1
                self._check_storage(root, files, info)
        except FileNotFoundError:
            return [], 0
        rows.sort(key=lambda row: (-row['time'], row['id']))
        return rows, skipped

    @staticmethod
    def _reserve(files, info):
        for _ in range(MAX_RESERVATIONS):
            key = 'mallow-' + uuid.uuid4().hex
            if _exists(files, key):
                continue
            try:
                fd = os.open(key + INFO_SUFFIX, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                             | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=info)
            except FileExistsError:
                continue
            return key, fd
        raise FileExistsError(errno.EEXIST, 'could not reserve a trash name')

    @staticmethod
    def _remove_info(info, key, expected):
        name = key + INFO_SUFFIX
        try:
            if entry_identity(os.stat(name, dir_fd=info, follow_symlinks=False)) != expected:
                return False
            os.unlink(name, dir_fd=info)
        except OSError:
            return False
        return sync_all(info)

    def _remove_reservation(self, files, info, key, expected):
        # A different process may use the standard trash without our lock.
        # Preserve metadata whenever a payload has appeared at its key.
        try:
            if _exists(files, key):
                return False
        except OSError:
            return False
        return self._remove_info(info, key, expected)

    def put(self, path, expected, expected_parent):
        original = self.source_path(path)
        parent = str(original.parent)
        if os.path.realpath(parent) != parent:
            raise ValueError('source path uses a symlink')
        with (open_directory(parent, expected_parent) as src,
              pin_entry(src, original.name, expected) as pinned,
              self._storage(write=True, create=True) as (root, files, info)):
            if any(os.fstat(fd).st_dev != expected_parent[0] for fd in (root, files, info)):
                raise OSError(errno.EXDEV, 'cross-device home trash unsupported')
            # Leave room for the new .trashinfo entry, including foreign
            # and unrelated names in the total scan budget.
            if len(self._names(info, reserve=1)) >= MAX_ITEMS:
                raise ValueError('Marshmallow home trash capacity exceeded')

            deletion_date = datetime.now().isoformat(timespec='seconds')
            parent_field = ':'.join(map(str, expected_parent))
            identity_field = ':'.join(map(str, expected[:-1]))
            data = (f'[Trash Info]\nPath={quote(path, safe="/")}\nDeletionDate={deletion_date}\n'
                    f'X-Marshmallow-Parent={parent_field}\nX-Marshmallow-Identity={identity_field}\n').encode('utf-8')
            if len(data) > MAX_INFO:
                raise ValueError('trash information too large')
            key, fd = self._reserve(files, info)
            meta_id = None
            try:
                meta_id = write_metadata(fd, data,
                                         lambda receipt: self._remove_reservation(files, info, key, receipt))
                os.fsync(info)
                # Other desktop trash writers need not take our flock.
                # Reject observed growth before moving the source; the
                # existing reservation cleanup preserves foreign entries.
                if len(self._names(info)) > MAX_ITEMS:
                    raise ValueError('Marshmallow home trash capacity exceeded')
                self._check_storage(root, files, info)
                verify_published_entry(info, str(self.path / 'info'), directory_identity(os.fstat(info)),
                                       key + INFO_SUFFIX, meta_id)
                verify_published_entry(src, parent, expected_parent, original.name, expected)
                rename_noreplace(src, original.name, files, key)
            except (OSError, ValueError):
                if meta_id is not None:
                    self._remove_reservation(files, info, key, meta_id)
                raise

            receipt = move_receipt(pinned, expected)
            synced = sync_all(src, files, info, root)
            try:
                self._check_storage(root, files, info)
                verify_moved(pinned, receipt, files, str(self.path / 'files'), key)
                verify_published_entry(info, str(self.path / 'info'), directory_identity(os.fstat(info)),
                                       key + INFO_SUFFIX, meta_id)
                if directory_identity(os.lstat(parent)) != expected_parent:
                    raise ValueError('source directory moved')
            except (OSError, ValueError):
                return 'moved-unconfirmed'
            return 'moved' if synced else 'moved-unsynced'

    def restore(self, record):
        if type(record) is not dict or record.get('backend') != 'standard':
            raise ValueError('home trash record required')
        key = record.get('id')
        if type(key) is not str or not KEY.fullmatch(key):
            raise ValueError('invalid home trash id')
        with self._storage(write=True) as (root, files, info):
            current = self._record(files, info, key)
            if current != record:
                raise ValueError('trash record changed')
            target = self.source_path(current['path'])
            parent, expected_parent = str(target.parent), current['parent']
            expected = current['identity']
            if os.path.realpath(parent) != parent:
                raise ValueError('restore path uses a symlink')
            with open_directory(parent, expected_parent) as dst, pin_entry(files, key, expected) as pinned:
                self._check_storage(root, files, info)
                verify_published_entry(info, str(self.path / 'info'), directory_identity(os.fstat(info)),
                                       key + INFO_SUFFIX, current['metadata'])
                if directory_identity(os.lstat(parent)) != expected_parent:
                    raise ValueError('original directory changed')
                verify_published_entry(files, str(self.path / 'files'), directory_identity(os.fstat(files)),
                                       key, expected)
                rename_noreplace(files, key, dst, target.name)
                receipt = move_receipt(pinned, expected)
                synced = sync_all(dst, files, info, root)
                try:
                    self._check_storage(root, files, info)
                    verify_moved(pinned, receipt, dst, parent, target.name)
                    if _exists(files, key):
                        raise ValueError('trash name reused')
                except (OSError, ValueError):
                    return 'restored-unconfirmed'
                if not synced:
                    return 'restored-unsynced'
                removed = self._remove_info(info, key, current['metadata'])
                # The final metadata-directory sync can outlast the previous
                # destination observation. Verify the pinned result again.
                try:
                    self._check_storage(root, files, info)
                    verify_moved(pinned, receipt, dst, parent, target.name)
                    if _exists(files, key) or (removed and _exists(info, key + INFO_SUFFIX)):
                        raise ValueError('trash name reused')
                except (OSError, ValueError):
                    return 'restored-unconfirmed'
                return 'restored' if removed else 'restored-unsynced'
