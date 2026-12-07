"""Bounded, read-only directory snapshots for the native file browser."""
from collections import OrderedDict
import os
import stat
import unicodedata
from pathlib import Path

from .files_preview import file_identity, folded_suffix, TEXT_SUFFIXES, IMAGE_SUFFIXES
from .files_open import BLOCKED_PATH, OPEN_SUFFIXES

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


def _scan_file_kinds(name, mode, parent_open_safe):
    """Classify a regular scandir entry in an already resolved absolute directory."""
    suffix = folded_suffix(name)
    preview = 'text' if suffix in TEXT_SUFFIXES else 'image' if suffix in IMAGE_SUFFIXES else ''
    # The separator is not a blocked character. Check the shared parent
    # once and the actual basename here. validate_open still independently
    # checks the full path and the pinned inode before reading its prefix.
    can_open = (parent_open_safe and not mode & 0o111
                and suffix in OPEN_SUFFIXES and BLOCKED_PATH.search(name) is None)
    return preview, can_open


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
    parent_open_safe = BLOCKED_PATH.search(directory) is None
    with os.scandir(directory) as entries:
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
            preview, can_open = (_scan_file_kinds(entry.name, mode, parent_open_safe)
                                 if kind == 'file' else ('', False))
            if preview or can_open:
                identities[entry.path] = file_identity(info)
            rows.append({'name': entry.name, 'path': entry.path, 'kind': kind,
                         'previewKind': preview, 'canOpen': can_open,
                         'hidden': entry.name.startswith('.'),
                         'size': info.st_size if kind == 'file' else 0,
                         'modifiedMs': info.st_mtime_ns // 1_000_000 if kind == 'file' else None})
    rows.sort(key=lambda row: (row['kind'] != 'directory', _key(row['name']), row['name']))
    return {'path': directory, 'parent': os.path.dirname(directory), 'rows': rows,
            'skipped': skipped, 'limited': limited, 'identities': identities}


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


class FileViewIndex:
    """Derived data for one immutable directory snapshot, shared by tabs."""
    def __init__(self, rows):
        self._rows = rows
        self._orders = {}
        self._results = OrderedDict()

    def _ordered(self, order):
        if 'name' not in self._orders:
            self._orders['name'] = [(row, _key(row['name'])) for row in self._rows]
        if order not in self._orders:
            def sort_key(item):
                row, folded = item
                name = (folded, row['name'])
                if row['kind'] == 'directory':
                    return (0, 0, *name)
                if row['kind'] != 'file':
                    return (2, 0, *name)
                value = row['size'] if order == 'size' else row['modifiedMs']
                return (1, -value, *name)
            self._orders[order] = sorted(self._orders['name'], key=sort_key)
        return self._orders[order]

    def visible(self, query, show_hidden, order='name'):
        if order not in SORT_ORDERS:
            raise ValueError('invalid sort order')
        needle = _key(query)
        key = (needle, bool(show_hidden), order)
        if key in self._results:
            self._results.move_to_end(key)
            return list(self._results[key])
        if not needle and order == 'name':
            # The first folder open needs no search index or extra sorting.
            result = tuple(row for row in self._rows if show_hidden or not row['hidden'])
        else:
            result = tuple(row for row, folded in self._ordered(order)
                           if (show_hidden or not row['hidden']) and needle in folded)
        self._results[key] = result
        if len(self._results) > 8:
            self._results.popitem(last=False)
        # Return a fresh list as before. Never expose cached list ownership.
        return list(result)
