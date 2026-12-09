"""Bounded, read-only directory snapshots for the native file browser."""
import os
import re
import stat
import unicodedata
from pathlib import Path

from .files_preview import file_identity, document_suffix, _preview_kind_from_suffix
from .files_properties import property_identity
from .files_open import _safe_candidate_path, _open_suffix_allowed
from .files_compat import _compat_suffix_allowed
from .files_mutations import directory_identity, entry_identity, open_directory

MAX_ENTRIES = 5000
SORT_ORDERS = ('name', 'size', 'modified')

FILTER_CATEGORIES = ('all', 'folder', 'file', '3d', 'image', 'document', 'media', 'archive', 'preview')
# Keep these display hints in sync with qml/FileTypes.js.
_CATEGORY_SUFFIXES = {
    '3d': frozenset('blend obj mtl fbx gltf glb usd usda usdc usdz stl abc ply dae'.split()),
    'image': frozenset('png jpg jpeg webp gif bmp tif tiff exr hdr psd svg avif'.split()),
    'document': frozenset(('txt md markdown log csv json py js qml rs toml yaml yml ini xml html css '
                           'pdf doc docx odt xls xlsx ods ppt pptx odp').split()),
    'media': frozenset('mp4 mov mkv webm avi mp3 wav flac ogg m4a aac opus'.split()),
    'archive': frozenset('zip 7z rar tar gz bz2 xz zst'.split()),
}


def _category_match(row, category):
    kind = row['kind']
    if category == 'folder':
        return kind == 'directory'
    if kind != 'file':
        return False
    if category == 'file':
        return True
    if category == 'preview':
        return bool(row.get('previewKind'))
    stem, dot, suffix = row['name'].rpartition('.')
    return bool(stem and dot and suffix.lower() in _CATEGORY_SUFFIXES[category])


def _key(value):
    return unicodedata.normalize('NFC', value).casefold()


def _name_key(value):
    # Alternating text and ASCII digit runs keep comparisons type-safe.
    # Compare significant digits by length and text, avoiding integer limits.
    parts = re.split(r'([0-9]+)', _key(value))
    padding = []
    for index in range(1, len(parts), 2):
        digits = parts[index]
        significant = digits.lstrip('0') or '0'
        parts[index] = (len(significant), significant)
        padding.append(len(digits))
    # Padding is only a tie-break after comparing every numeric segment.
    return tuple(parts), tuple(padding), value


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
    directory_id = directory_identity(os.lstat(directory))
    # Retry only observed changes to the same directory, never a replacement.
    # Keep the ordinary scan bounded even for continuously changing folders.
    for _ in range(2):
        snapshot = _scan_once(directory, directory_id, limit)
        if snapshot is not None:
            return snapshot
    raise ValueError('directory changed during scan')


def _scan_hints(path, mode):
    """Share metadata-only classification; never an execution approval."""
    if not stat.S_ISREG(mode):
        return '', False, False
    suffix = document_suffix(path)
    preview = _preview_kind_from_suffix(suffix)
    can_open = _open_suffix_allowed(suffix, mode)
    can_compat = len(path) <= 4096 and _compat_suffix_allowed(suffix, mode)
    if (can_open or can_compat) and not _safe_candidate_path(path):
        can_open = can_compat = False
    return preview, can_open, can_compat


def _scan_once(directory, directory_id, limit):
    rows, skipped, limited = [], 0, False
    identities = {}
    mutation_identities = {}
    selection_identities = {}
    uid = os.getuid()
    with open_directory(directory, directory_id) as fd, os.scandir(fd) as entries:
        root_info = os.fstat(fd)
        before = entry_identity(root_info)
        property_identities = {directory: property_identity(root_info)}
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
            selection_identities[entry_path] = (info.st_dev, info.st_ino, stat.S_IFMT(mode), info.st_ctime_ns)
            preview, can_open, can_compat = _scan_hints(entry_path, mode)
            if kind == 'file':
                identities[entry_path] = file_identity(info)
            if kind in ('file', 'directory'):
                property_identities[entry_path] = property_identity(info)
                mutation_identities[entry_path] = entry_identity(info)
            rows.append({'name': entry.name, 'path': entry_path, 'kind': kind,
                         'previewKind': preview, 'canOpen': can_open, 'canCompat': can_compat,
                         'canTrash': kind == 'file' and info.st_uid == uid and info.st_nlink == 1,
                         'hidden': entry.name.startswith('.'),
                         'size': info.st_size if kind == 'file' else 0,
                         'modifiedMs': info.st_mtime_ns // 1_000_000 if kind == 'file' else None})
        rows.sort(key=lambda row: (row['kind'] != 'directory', *_name_key(row['name'])))
        after = os.lstat(directory)
        if directory_identity(after) != directory_id:
            raise ValueError('directory changed during scan')
        if entry_identity(after) != before:
            return None
    return {'path': directory, 'parent': os.path.dirname(directory), 'rows': rows,
            'skipped': skipped, 'limited': limited, 'identities': identities,
            'nameOrdered': True,
            'directoryIdentity': directory_id, 'mutationIdentities': mutation_identities,
            'selectionIdentities': selection_identities, 'propertyIdentities': property_identities}


def index_names(rows):
    """Cache the search key by exact filename without changing the rows."""
    return {row['name']: _key(row['name']) for row in rows}


def filter_rows(rows, query, show_hidden, order='name', *,
                name_keys=None, name_ordered=False, category='all', _needle=None):
    if order not in SORT_ORDERS:
        raise ValueError('invalid sort order')
    if category not in FILTER_CATEGORIES:
        raise ValueError('invalid filter category')
    needle = _key(query) if _needle is None else _needle
    name_key = _key if name_keys is None else name_keys.__getitem__
    visible = [row for row in rows if (show_hidden or not row['hidden'])
               and (not needle or needle in name_key(row['name']))
               and (category == 'all' or _category_match(row, category))]
    if order == 'name':
        # The scan already returns folder-first name order.
        return visible

    def primary_key(row):
        # Never treat a directory's inode size as the size of its contents,
        # or special files/links as ordinary files with zero bytes.
        if row['kind'] == 'directory':
            return (0, 0)
        if row['kind'] != 'file':
            return (2, 0)
        value = row['size'] if order == 'size' else row['modifiedMs']
        return (1, -value)

    if name_ordered:
        # The scan has already established natural name order within each
        # group. Python's stable sort preserves it for equal primary keys.
        visible.sort(key=primary_key)
    else:
        # Callers without a scan-order guarantee retain the original ordering.
        visible.sort(key=lambda row: (*primary_key(row), *_name_key(row['name'])))
    return visible
