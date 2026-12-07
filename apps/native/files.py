"""Bounded, read-only directory snapshots for the native file browser."""
import os
import stat
import unicodedata
from pathlib import Path
from contextlib import ExitStack

from .files_preview import file_identity, preview_kind
from .files_open import open_candidate
from .files_trash import directory_identity, identity as trash_identity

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
    trash_identities = {}
    with ExitStack() as stack:
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        stack.callback(os.close, fd)
        directory_id = directory_identity(os.fstat(fd))
        entries = stack.enter_context(os.scandir(fd))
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
            entry_path = os.path.join(directory, entry.name)
            preview = preview_kind(entry_path) if kind == 'file' else ''
            can_open = open_candidate(entry_path, mode)
            if preview or can_open:
                identities[entry_path] = file_identity(info)
            if kind == 'file' and info.st_uid == os.getuid():
                trash_identities[entry_path] = trash_identity(info)
            rows.append({'name': entry.name, 'path': entry_path, 'kind': kind,
                         'previewKind': preview, 'canOpen': can_open,
                         'hidden': entry.name.startswith('.'),
                         'size': info.st_size if kind == 'file' else 0,
                         'modifiedMs': info.st_mtime_ns // 1_000_000 if kind == 'file' else None})
        if directory_identity(os.lstat(directory)) != directory_id:
            raise ValueError('directory changed during scan')
    rows.sort(key=lambda row: (row['kind'] != 'directory', _key(row['name']), row['name']))
    return {'path': directory, 'parent': os.path.dirname(directory), 'rows': rows,
            'skipped': skipped, 'limited': limited, 'identities': identities,
            'trashDirectoryIdentity': directory_id, 'trashIdentities': trash_identities}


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
