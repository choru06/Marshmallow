"""Bounded installed-family browsing and private favorite identities."""
import os
import re
from pathlib import Path
import sqlite3
import stat
import unicodedata
from .notes_store import private_path

MAX_FAMILIES = 4096
MAX_FAVORITES = 512
# Four UTF-8 bytes per code point plus SQLite row/header overhead.
MAX_FAVORITE_ROW_BYTES = 4 * 256 + 1024
SCHEMA = 'CREATE TABLE favorites (family TEXT PRIMARY KEY NOT NULL)'


def valid_name(value):
    return type(value) is str and 0 < len(value) <= 256 and value.isprintable()


def key(value):
    return unicodedata.normalize('NFC', value).casefold()


def catalog(names):
    unique = sorted({name for name in names if valid_name(name)}, key=lambda name: (key(name), name))
    return unique[:MAX_FAMILIES], len(unique) > MAX_FAMILIES


_INITIALS = 'ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ'
_INITIAL_TERM = re.compile(f'[{_INITIALS}ᄀ-ᄒ]+')
_INITIAL_CHAR = re.compile('[가-힣ᄀ-ᄒ]')
_LEADING_TO_COMPAT = str.maketrans({chr(0x1100 + i): ch for i, ch in enumerate(_INITIALS)})


def search_terms(query):
    needle = key(query).strip()
    if len(needle) > 2 and needle.startswith('"') and needle.endswith('"'):
        return (needle[1:-1],), {}
    terms = tuple(sorted(set(needle.split()), key=lambda term: (-len(term), term)))
    return terms, {term: term.translate(_LEADING_TO_COMPAT) for term in terms
                   if _INITIAL_TERM.fullmatch(term)}


def initial_key(normalized):
    """Project Hangul initials without joining across separators."""
    def replace(match):
        code = ord(match[0])
        return _INITIALS[(code - 0xAC00) // 588 if code >= 0xAC00 else code - 0x1100]
    return _INITIAL_CHAR.sub(replace, normalized)


def _matches_initials(name, normalized, terms, initials, projections):
    projected = None
    for term in terms:
        if term in normalized:
            continue
        initial = initials.get(term)
        if initial is None:
            return False
        if projected is None:
            projected = projections.get(name)
            if projected is None:
                projected = projections[name] = initial_key(normalized)
        if initial not in projected:
            return False
    return True


def filtered(names, favorites, query, only_favorites):
    if type(query) is not str or len(query) > 120 or type(only_favorites) is not bool:
        raise ValueError('invalid-filter')
    terms, initials = search_terms(query)
    rows = []
    projections = {}
    for name in names:
        if only_favorites and name not in favorites:
            continue
        if terms:
            normalized = key(name)
            if initials:
                if not _matches_initials(name, normalized, terms, initials, projections):
                    continue
            elif not all(term in normalized for term in terms):
                continue
        rows.append(dict(family=name, favorite=name in favorites))
    return rows


class FontSearchIndex:
    """One bounded catalog generation; favorites remain live per query."""
    def __init__(self, names):
        self._names = tuple(names)
        self._normalized = None
        self._keys = {}
        self._projections = {}
        self._last_terms = ()
        self._last_initials = {}
        self._last_matches = ()

    def _name_key(self, name):
        normalized = self._keys.get(name)
        if normalized is None:
            normalized = self._keys[name] = key(name)
        return normalized

    def filter(self, favorites, query, only_favorites):
        if type(query) is not str or len(query) > 120 or type(only_favorites) is not bool:
            raise ValueError('invalid-filter')
        if not query.strip():
            return [dict(family=name, favorite=name in favorites) for name in self._names
                    if not only_favorites or name in favorites]
        terms, initials = search_terms(query)
        if only_favorites:
            # Sparse favorites populate only the keys they actually use.
            candidates = ((name, self._name_key(name)) for name in self._names if name in favorites)
        else:
            if self._normalized is None:
                self._normalized = tuple((name, self._name_key(name)) for name in self._names)
            candidates = self._normalized
            # A literal substring implies an older literal substring, and
            # an initial term implies an older initial term. Never reuse a
            # quoted literal hit for a newly broadened initial query.
            if self._last_terms and all(any(old in new and (old in self._last_initials) == (new in initials)
                                            for new in terms) for old in self._last_terms):
                candidates = self._last_matches
        if not only_favorites and terms == self._last_terms and initials == self._last_initials:
            matches = candidates
        elif initials:
            matches = tuple(entry for entry in candidates
                            if _matches_initials(*entry, terms, initials, self._projections))
        elif len(terms) == 1:
            term = terms[0]
            matches = tuple(entry for entry in candidates if term in entry[1])
        else:
            matches = tuple(entry for entry in candidates if all(term in entry[1] for term in terms))
        if not only_favorites:
            self._last_terms = terms
            self._last_initials = initials
            self._last_matches = matches
        return [dict(family=name, favorite=name in favorites) for name, _ in matches]


def data_path():
    configured = os.environ.get('XDG_DATA_HOME', '')
    root = Path(configured) if configured and Path(configured).is_absolute() else Path.home() / '.local/share'
    return root / 'marshmallow' / 'fonts' / 'favorites.sqlite3'


class Favorites:
    def __init__(self, path):
        self.path = private_path(path)
        self._directory_info = self.path.parent.lstat()
        self._file_info = self.path.lstat()
        self._invalid = False
        self._check_storage()
        self.db = sqlite3.connect(self.path, timeout=0.2, isolation_level=None)
        try:
            self._check_storage()
            self.db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_FAVORITE_ROW_BYTES)
            self.db.execute('PRAGMA trusted_schema=OFF')
            # Existing stores need only a read snapshot. Release it before
            # acquiring a writer lock, then recheck concurrent creation.
            for write in (False, True):
                self._check_storage()
                self.db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
                version = self.db.execute('PRAGMA user_version').fetchone()[0]
                objects = self.db.execute("SELECT type,name,sql FROM sqlite_master WHERE name NOT GLOB 'sqlite_*' LIMIT 2").fetchall()
                if version == 1 and objects == [('table', 'favorites', SCHEMA)]:
                    self._check_storage()
                    self.db.execute('COMMIT')
                    self._check_storage()
                    break
                if version != 0 or objects:
                    raise ValueError('unsupported-schema')
                if write:
                    self.db.execute(SCHEMA)
                    self.db.execute('PRAGMA user_version=1')
                self._check_storage()
                self.db.execute('COMMIT')
                self._check_storage()
        except BaseException:
            self.db.close()
            raise

    def _check_storage(self):
        if self._invalid:
            raise ValueError('unsafe-storage')
        try:
            directory = self.path.parent.lstat()
            info = self.path.lstat()
            if (not os.path.samestat(directory, self._directory_info)
                    or not stat.S_ISDIR(directory.st_mode) or directory.st_uid != os.getuid()
                    or directory.st_mode & 0o077
                    or not os.path.samestat(info, self._file_info)
                    or not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_mode & 0o077 or info.st_nlink != 1):
                raise ValueError('unsafe-storage')
        except (OSError, ValueError) as error:
            # A retired connection must never be revived by restoring its name.
            self._invalid = True
            raise ValueError('unsafe-storage') from error

    def close(self):
        self.db.close()

    def names(self):
        self._check_storage()
        try:
            rows = [row[0] for row in self.db.execute('SELECT family FROM favorites LIMIT ?', (MAX_FAVORITES + 1,))]
        except sqlite3.DataError as error:
            raise ValueError('invalid-favorites') from error
        self._check_storage()
        if len(rows) > MAX_FAVORITES or not all(valid_name(name) for name in rows):
            raise ValueError('invalid-favorites')
        return set(rows)

    def set(self, family, enabled):
        if not valid_name(family) or type(enabled) is not bool:
            raise ValueError('invalid-favorite')
        self._check_storage()
        self.db.execute('BEGIN IMMEDIATE')
        try:
            existing = self.names()
            if enabled:
                if family not in existing and len(existing) >= MAX_FAVORITES:
                    raise ValueError('favorite-limit')
                self.db.execute('INSERT OR IGNORE INTO favorites VALUES (?)', (family,))
            else:
                self.db.execute('DELETE FROM favorites WHERE family=?', (family,))
            self._check_storage()
            self.db.execute('COMMIT')
            # Report success only for the still-approved storage identity.
            self._check_storage()
        except BaseException:
            if self.db.in_transaction:
                self.db.execute('ROLLBACK')
            raise
