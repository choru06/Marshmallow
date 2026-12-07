"""Bounded, read-only directory snapshots for the native file browser."""
import os
import stat
import unicodedata
from pathlib import Path

from .files_preview import file_identity, preview_kind
from .files_copy import copy_identity, directory_identity
from .files_open import open_candidate

MAX_ENTRIES = 5000
SORT_ORDERS = ('name', 'size', 'modified')


def _key(value):
    return unicodedata.normalize('NFC', value).casefold()


def _utf8(value):
    try:
        value.encode('utf-8')
        return True
    except UnicodeError:
        return False


def scan_directory(path, *, limit=MAX_ENTRIES):
    if not isinstance(path, str) or not os.path.isabs(path) or '\0' in path or not _utf8(path):
        raise ValueError('invalid absolute path')
    if type(limit) is not int or not 1 <= limit <= MAX_ENTRIES:
        raise ValueError('invalid entry limit')
    directory = str(Path(path).resolve(strict=True))
    if not _utf8(directory):
        raise ValueError('invalid resolved path')
    rows, skipped, limited = [], 0, False
    identities = {}
    copy_ids = {}
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        directory_id = directory_identity(os.fstat(fd))
        with os.scandir(fd) as entries:
            for index, entry in enumerate(entries):
                if index >= limit:
                    limited = True
                    break
                if not _utf8(entry.name):
                    skipped += 1
                    continue
                try:
                    info = entry.stat(follow_symlinks=False)
                except OSError:
                    skipped += 1
                    continue
                mode = info.st_mode
                kind = ('directory' if stat.S_ISDIR(mode) else 'file' if stat.S_ISREG(mode)
                        else 'link' if stat.S_ISLNK(mode) else 'other')
                path = os.path.join(directory, entry.name)
                if kind == 'file':
                    copy_ids[path] = copy_identity(info)
                preview = preview_kind(path) if kind == 'file' else ''
                can_open = open_candidate(path, mode)
                if preview or can_open:
                    identities[path] = file_identity(info)
                rows.append({'name': entry.name, 'path': path, 'kind': kind,
                             'previewKind': preview, 'canOpen': can_open,
                             'hidden': entry.name.startswith('.'),
                             'size': info.st_size if kind == 'file' else 0,
                             'modifiedMs': info.st_mtime_ns // 1_000_000 if kind == 'file' else None})
        if directory_identity(os.lstat(directory)) != directory_id:
            raise ValueError('directory changed during scan')
    finally:
        os.close(fd)
    rows.sort(key=lambda row: (row['kind'] != 'directory', _key(row['name']), row['name']))
    return {'path': directory, 'parent': os.path.dirname(directory), 'rows': rows,
            'skipped': skipped, 'limited': limited, 'identities': identities,
            'copyIdentities': copy_ids, 'directoryIdentity': directory_id}


def filter_rows(rows, query, show_hidden, order='name'):
    if order not in SORT_ORDERS:
        raise ValueError('invalid sort order')
    needle = _key(query)
    visible = [row for row in rows if (show_hidden or not row['hidden'])
               and (not needle or needle in _key(row['name']))]
    if order == 'name':
        # The scan already returns folder-first name order.
        return visible

    def sort_key(row):
        # Never treat a directory's inode size as the size of its contents,
        # or special files/links as ordinary files with zero bytes.
        name = (_key(row['name']), row['name'])
        if row['kind'] == 'directory':
            return (0, 0, *name)
        if row['kind'] != 'file':
            return (2, 0, *name)
        value = row['size'] if order == 'size' else row['modifiedMs']
        return (1, -value, *name)

    return sorted(visible, key=sort_key)
