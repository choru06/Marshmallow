"""Bounded, read-only directory snapshots for the native file browser."""
import os
import stat
import unicodedata
from pathlib import Path

from .files_preview import file_identity, preview_kind
from .files_copy import copy_identity, directory_identity

MAX_ENTRIES = 5000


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
                if preview:
                    identities[path] = file_identity(info)
                rows.append({'name': entry.name, 'path': path, 'kind': kind,
                             'previewKind': preview,
                             'hidden': entry.name.startswith('.'),
                             'size': info.st_size if kind == 'file' else 0})
    finally:
        os.close(fd)
    rows.sort(key=lambda row: (row['kind'] != 'directory', _key(row['name']), row['name']))
    return {'path': directory, 'parent': os.path.dirname(directory), 'rows': rows,
            'skipped': skipped, 'limited': limited, 'identities': identities,
            'copyIdentities': copy_ids, 'directoryIdentity': directory_id}


def filter_rows(rows, query, show_hidden):
    needle = _key(query)
    return [row for row in rows if (show_hidden or not row['hidden'])
            and (not needle or needle in _key(row['name']))]
