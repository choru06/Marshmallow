"""Bounded, read-only directory snapshots for the native file browser."""
import os
import re
import stat
import unicodedata
from pathlib import Path

from .files_preview import file_identity, document_suffix, _preview_kind_from_suffix
from .files_properties import property_identity
from .files_open import UNSAFE_PATH, _safe_candidate_path, _open_suffix_allowed
from .files_compat import _compat_suffix_allowed
from .files_mutations import directory_identity, entry_identity, open_directory

MAX_ENTRIES = 5000
SORT_ORDERS = ('name', 'size', 'modified', 'name-desc', 'size-asc', 'modified-asc')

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


_NAME_DIGITS = re.compile(r'([0-9]+)')


def _name_key(value):
    # Alternating text and ASCII digit runs keep comparisons type-safe.
    # Compare significant digits by length and text, avoiding integer limits.
    parts = _NAME_DIGITS.split(_key(value))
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


def _scan_hints(path, mode, name=None, directory_safe=False):
    """Share metadata-only classification; never an execution approval."""
    if not stat.S_ISREG(mode):
        return '', False, False
    suffix = document_suffix(path if name is None else name)
    preview = _preview_kind_from_suffix(suffix)
    can_open = _open_suffix_allowed(suffix, mode)
    can_compat = len(path) <= 4096 and _compat_suffix_allowed(suffix, mode)
    if (can_open or can_compat) and not (
            _safe_candidate_path(path) if name is None else
            directory_safe and UNSAFE_PATH.search(name) is None):
        can_open = can_compat = False
    return preview, can_open, can_compat


def _scan_once(directory, directory_id, limit):
    rows, skipped, limited = [], 0, False
    identities = {}
    mutation_identities = {}
    selection_identities = {}
    uid = os.getuid()
    # scandir names are single path components; a slash cannot be unsafe.
    directory_safe = _safe_candidate_path(directory)
    with open_directory(directory, directory_id) as fd, os.scandir(fd) as entries:
        root_info = os.fstat(fd)
        before = entry_identity(root_info)
        property_identities = {directory: property_identity(root_info)}
        for index, entry in enumerate(entries):
            if index >= limit:
                limited = True
                break
            name = entry.name
            if not _utf8(name):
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
            entry_path = os.path.join(directory, name)
            selection_identities[entry_path] = (info.st_dev, info.st_ino, stat.S_IFMT(mode), info.st_ctime_ns)
            preview, can_open, can_compat = _scan_hints(entry_path, mode, name, directory_safe)
            if kind == 'file':
                identities[entry_path] = file_identity(info)
            if kind in ('file', 'directory'):
                property_identities[entry_path] = property_identity(info)
                mutation_identities[entry_path] = entry_identity(info)
            rows.append({'name': name, 'path': entry_path, 'kind': kind,
                         'previewKind': preview, 'canOpen': can_open, 'canCompat': can_compat,
                         'canTrash': kind == 'file' and info.st_uid == uid and info.st_nlink == 1,
                         'hidden': name.startswith('.'),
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


def search_terms(query):
    """Canonical AND terms; enclosing double quotes request one literal phrase."""
    needle = _key(query)
    if len(needle) > 2 and needle.startswith('"') and needle.endswith('"'):
        return (needle[1:-1],)
    return tuple(sorted(set(needle.split()), key=lambda term: (-len(term), term)))


_INITIALS = 'ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ'
_INITIAL_TERM = re.compile(f'[{_INITIALS}ᄀ-ᄒ]+')
_INITIAL_CHAR = re.compile('[가-힣ᄀ-ᄒ]')
_LEADING_TO_COMPAT = str.maketrans({chr(0x1100 + i): ch for i, ch in enumerate(_INITIALS)})


def initial_terms(query, terms):
    # Whole quoted phrases and mixed syllable/Latin terms remain literal.
    if len(query) > 2 and query.startswith('"') and query.endswith('"'):
        return {}
    return {term: term.translate(_LEADING_TO_COMPAT) for term in terms
            if _INITIAL_TERM.fullmatch(term)}


def initial_key(key):
    """Project an NFC search key without joining across separators."""
    def replace(match):
        code = ord(match[0])
        return _INITIALS[(code - 0xAC00) // 588 if code >= 0xAC00 else code - 0x1100]
    return _INITIAL_CHAR.sub(replace, key)


class _LazyInitialIndex(dict):
    """At most one projection per exact name in the tab's current snapshot."""
    def __init__(self, name_keys):
        super().__init__()
        self._name_keys = name_keys

    def __missing__(self, name):
        projected = initial_key(self._name_keys[name])
        self[name] = projected
        return projected

    def complete(self):
        # Widening to an initial-only query may need most of the names.
        # Fill the remaining entries without per-name missing dispatch.
        for name, key in self._name_keys.items():
            if name not in self:
                self[name] = initial_key(key)
        return dict(self)


def index_initials(name_keys, *, eager=True):
    if not eager:
        return _LazyInitialIndex(name_keys)
    return {name: initial_key(key) for name, key in name_keys.items()}


def search_refines(previous, current):
    # Each old term must follow from at least one new term. A raw prefix or
    # concatenated query is insufficient when a phrase is split into words.
    return all(any(old in new for new in current) for old in previous)


def filter_rows(rows, query, show_hidden, order='name', *,
                name_keys=None, name_ordered=False, category='all', _terms=None,
                initial_keys=None):
    if order not in SORT_ORDERS:
        raise ValueError('invalid sort order')
    if category not in FILTER_CATEGORIES:
        raise ValueError('invalid filter category')
    terms = search_terms(query) if _terms is None else _terms
    name_key = _key if name_keys is None else name_keys.__getitem__
    needle = terms[0] if terms else ''
    initials = initial_terms(query, terms)
    if initials:
        # Literal terms cannot match the projected name. Reject those rows
        # before consulting the (possibly lazy) initial index.
        literals = tuple(term for term in terms if term not in initials)
        pairs = tuple(initials.items())

        def matches(row):
            name = row['name']
            key = name_key(name)
            for term in literals:
                if term not in key:
                    return False
            projected = None
            for term, initial in pairs:
                if term in key:
                    continue
                if projected is None:
                    projected = initial_key(key) if initial_keys is None else initial_keys[name]
                if initial not in projected:
                    return False
            return True
        visible = [row for row in rows if (show_hidden or not row['hidden'])
                   and (category == 'all' or _category_match(row, category))
                   and matches(row)]
    elif len(terms) <= 1:
        # Preserve the inexpensive single-term and empty-query paths.
        visible = [row for row in rows if (show_hidden or not row['hidden'])
                   and (not needle or needle in name_key(row['name']))
                   and (category == 'all' or _category_match(row, category))]
    else:
        remaining = terms[1:]
        visible = [row for row in rows if (show_hidden or not row['hidden'])
                   and needle in (key := name_key(row['name']))
                   and all(term in key for term in remaining)
                   and (category == 'all' or _category_match(row, category))]
    if order == 'name':
        # The scan already returns folder-first name order.
        return visible

    if order == 'name-desc':
        # Reverse each name group, not the folder-first partition itself.
        # A scan already supplies natural name order; unmarked callers may not.
        if not name_ordered:
            visible.sort(key=lambda row: _name_key(row['name']))
        folders = [row for row in reversed(visible) if row['kind'] == 'directory']
        others = [row for row in reversed(visible) if row['kind'] != 'directory']
        return folders + others

    def primary_key(row):
        # Never treat a directory's inode size as the size of its contents,
        # or special files/links as ordinary files with zero bytes.
        if row['kind'] == 'directory':
            return (0, 0)
        if row['kind'] != 'file':
            return (2, 0)
        value = row['size'] if order in ('size', 'size-asc') else row['modifiedMs']
        return (1, value if order in ('size-asc', 'modified-asc') else -value)

    if name_ordered:
        # The scan has already established natural name order within each
        # group. Python's stable sort preserves it for equal primary keys.
        visible.sort(key=primary_key)
    else:
        # Callers without a scan-order guarantee retain the original ordering.
        visible.sort(key=lambda row: (*primary_key(row), *_name_key(row['name'])))
    return visible
