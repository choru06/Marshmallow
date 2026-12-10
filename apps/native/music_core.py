"""Private local music library and bounded embedded-art extraction."""
from collections import OrderedDict
from contextlib import contextmanager
from functools import cache as cache_key
from itertools import groupby
from operator import itemgetter
from io import BytesIO
import math
import json
import re
import os
from pathlib import Path
import sqlite3
import stat
import sys
import uuid

import mutagen
from PIL import Image
from .notes_store import PrivateStorageIdentity, search_key

MAX_TRACKS = 1000
MAX_BATCH = 32
MAX_FOLDER_TRACKS = 256
MAX_FOLDER_ENTRIES = 5000
MAX_PLAYLISTS = 100
MAX_FILE = 256 * 1024 * 1024
MAX_ART = 4 * 1024 * 1024
SUFFIXES = {'.mp3', '.flac', '.m4a', '.ogg', '.opus', '.wav'}
SCHEMA = '''CREATE TABLE tracks (
    id TEXT PRIMARY KEY NOT NULL, path TEXT UNIQUE NOT NULL, identity TEXT NOT NULL,
    title TEXT NOT NULL, artist TEXT NOT NULL, album TEXT NOT NULL,
    duration INTEGER NOT NULL, art BLOB NOT NULL
)'''

PLAYLIST_SCHEMA = '''CREATE TABLE playlists (
    id TEXT PRIMARY KEY NOT NULL, name TEXT UNIQUE NOT NULL, trackIds TEXT NOT NULL
)'''


def data_path():
    configured = os.environ.get('XDG_DATA_HOME', '')
    root = Path(configured) if configured and Path(configured).is_absolute() else Path.home() / '.local/share'
    return root / 'marshmallow' / 'music' / 'library.sqlite3'


def fingerprint(info):
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_FILE:
        raise ValueError('file-type')
    return ':'.join(str(v) for v in (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns))


def _validate_observation(row):
    path = Path(row['path'])
    if not path.is_absolute() or path.suffix.lower() not in SUFFIXES:
        raise ValueError('file-type')
    if fingerprint(path.lstat()) != row['identity']:
        raise ValueError('changed-file')


def safe_text(value):
    if isinstance(value, (list, tuple)):
        value = value[0] if value else ''
    if hasattr(value, 'text'):
        return safe_text(value.text)
    return ''.join(c for c in str(value or '')[:256] if c.isprintable()).strip()


def thumbnail(raw):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_ART:
        return b''
    try:
        with Image.open(BytesIO(raw), formats=['PNG', 'JPEG']) as image:
            if image.width * image.height > 4096 * 4096 or max(image.size) > 4096:
                return b''
            image.thumbnail((256, 256))
            output = BytesIO()
            image.convert('RGB').save(output, format='JPEG', quality=80)
            result = output.getvalue()
            return result if len(result) <= 65536 else b''
    except (OSError, ValueError, Image.DecompressionBombError):
        return b''


class _BatchArtwork:
    """Bounded exact-byte reuse for successful covers in one import batch."""
    def __init__(self, max_entries=4, max_bytes=4 * 1024 * 1024):
        self.entries = OrderedDict()
        self.bytes = 0
        self.max_entries = max_entries
        self.max_bytes = max_bytes

    def render(self, raw):
        # MP4Cover is a bytes subclass; a plain immutable key is sufficient.
        if not isinstance(raw, bytes) or not 0 < len(raw) <= min(MAX_ART, self.max_bytes):
            return thumbnail(raw)
        source = bytes(raw)
        # A small index avoids hashing every large unique image. A hit is
        # authorized only by the complete bytes, never by this signature.
        key = (len(source), source[:32], source[-32:])
        entry = self.entries.get(key)
        if entry is not None and entry[0] == source:
            self.entries.move_to_end(key)
            return entry[1]
        result = thumbnail(raw)
        cost = len(source) + len(result)
        if result and self.max_entries > 0 and cost <= self.max_bytes:
            if entry is not None:
                del self.entries[key]
                self.bytes -= len(entry[0]) + len(entry[1])
            while self.entries and (len(self.entries) >= self.max_entries or self.bytes + cost > self.max_bytes):
                _, (old, value) = self.entries.popitem(last=False)
                self.bytes -= len(old) + len(value)
            self.entries[key] = (source, result)
            self.bytes += cost
        return result


class InspectionCache:
    """One import worker's bounded cache of immutable observations, not file authority."""
    def __init__(self, max_entries=MAX_FOLDER_TRACKS, max_bytes=20 * 1024 * 1024):
        self.max_entries = max_entries
        self.max_bytes = max_bytes
        self.clear()

    def clear(self):
        self.entries = OrderedDict()
        self.bytes = 0

    def get(self, key):
        entry = self.entries.get(key)
        if entry is None:
            return None
        self.entries.move_to_end(key)
        return dict(zip(('title', 'artist', 'album', 'duration', 'art'), entry[0]))

    def remember(self, key, row):
        if key in self.entries:
            return
        values = tuple(row[k] for k in ('title', 'artist', 'album', 'duration', 'art'))
        cost = (sys.getsizeof(key) + sys.getsizeof(values)
                + sum(sys.getsizeof(v) for v in (*key, *values)) + 256)
        if not self.max_entries or cost > self.max_bytes:
            return
        while self.entries and (len(self.entries) >= self.max_entries or self.bytes + cost > self.max_bytes):
            _, (_, removed) = self.entries.popitem(last=False)
            self.bytes -= removed
        self.entries[key] = (values, cost)
        self.bytes += cost


def inspect_track(value, *, cache=None, _artwork=None):
    path = Path(value)
    if not path.is_absolute() or path.suffix.lower() not in SUFFIXES:
        raise ValueError('file-type')
    before = fingerprint(path.lstat())
    pinned = os.open(path, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        if fingerprint(os.fstat(pinned)) != before:
            raise ValueError('changed-file')
        fd = os.open(f'/proc/self/fd/{pinned}', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            with os.fdopen(fd, 'rb', closefd=False) as stream:
                if fingerprint(os.fstat(stream.fileno())) != before:
                    raise ValueError('changed-file')
                # Include the name because an untagged file uses its stem as
                # title. A folder scan's temporary procfd path is not stable.
                key = (before, path.name)
                observed = cache.get(key) if cache is not None else None
                if observed is not None:
                    row = dict(observed, path=str(path), identity=before)
                else:
                    media = mutagen.File(stream)
                    if media is None or not hasattr(media.info, 'length'):
                        raise ValueError('file-type')
                    length = media.info.length
                    if not math.isfinite(length) or not 0 < length <= 86400:
                        raise ValueError('file-type')
                    tags = media.tags or {}
                    def field(*keys):
                        return next((result for key in keys if (result := safe_text(tags.get(key)))), '')
                    art = b''
                    pictures = getattr(media, 'pictures', [])
                    if pictures:
                        art = pictures[0].data
                    elif hasattr(tags, 'getall'):
                        pictures = tags.getall('APIC')
                        if pictures:
                            art = pictures[0].data
                    elif tags.get('covr'):
                        art = tags['covr'][0]
                    row = {'path': str(path), 'identity': before, 'title': field('TIT2', 'title', '\xa9nam') or safe_text(path.stem) or '—',
                           'artist': field('TPE1', 'artist', '\xa9ART'), 'album': field('TALB', 'album', '\xa9alb'),
                           'duration': round(length * 1000), 'art': thumbnail(art) if _artwork is None else _artwork.render(art)}
                if (fingerprint(os.fstat(stream.fileno())) != before
                        or fingerprint(path.lstat()) != before):
                    raise ValueError('changed-file')
        finally:
            os.close(fd)
    finally:
        os.close(pinned)
    if cache is not None and observed is None and (not art or row["art"]):
        cache.remember(key, row)
    return row

def inspect_batch(paths, limit=MAX_BATCH, *, cache=None):
    if not paths or len(paths) > min(limit, MAX_FOLDER_TRACKS):
        raise ValueError('batch-limit')
    rows, skipped = [], 0
    unique = dict.fromkeys(paths)
    artwork = _BatchArtwork() if len(unique) > 1 else None
    for path in unique:
        try:
            rows.append(inspect_track(path, cache=cache, _artwork=artwork))
        except (OSError, ValueError, mutagen.MutagenError, OverflowError):
            skipped += 1
    return rows, skipped


def inspect_folder(value, *, cache=None):
    folder = Path(value)
    if not folder.is_absolute() or not stat.S_ISDIR(folder.lstat().st_mode):
        raise ValueError('folder-type')
    def stamp(info):
        return (info.st_dev, info.st_ino, info.st_mode, info.st_mtime_ns, info.st_ctime_ns)

    before = stamp(folder.lstat())
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        if stamp(os.fstat(fd)) != before:
            raise ValueError('changed-folder')
        paths = []
        pinned = Path(f'/proc/self/fd/{fd}')
        with os.scandir(fd) as entries:
            for index, entry in enumerate(entries):
                if index >= MAX_FOLDER_ENTRIES:
                    raise ValueError('folder-limit')
                # A DirEntry name is one component. A leading-only dot
                # is not a suffix; later dots have the same Path semantics.
                name = entry.name
                dot = name.rfind('.')
                if dot > 0 and name[dot:].lower() in SUFFIXES and entry.is_file(follow_symlinks=False):
                    paths.append(pinned / name)
                    if len(paths) > MAX_FOLDER_TRACKS:
                        raise ValueError('folder-limit')
        paths.sort(key=lambda p: (p.name.casefold(), p.name))
        options = {} if cache is None else {'cache': cache}
        rows, skipped = inspect_batch(paths, MAX_FOLDER_TRACKS, **options) if paths else ([], 0)
        if stamp(os.fstat(fd)) != before or stamp(folder.lstat()) != before:
            raise ValueError('changed-folder')
        for row in rows:
            row['path'] = str(folder / Path(row['path']).name)
            _validate_observation(row)
        return rows, skipped
    finally:
        os.close(fd)


def _bounded_text(column, byte_limit):
    # Only fixed internal column names and limits reach this SQL builder.
    return (f"CASE WHEN typeof({column})='text' AND length(CAST({column} AS BLOB))"
            f"<={byte_limit} THEN {column} END AS {column}")


_TRACK_ID = _bounded_text('id', 32)
_TRACK_PATH = _bounded_text('path', 4096)
_TRACK_IDENTITY = _bounded_text('identity', 256)
_TRACK_METADATA = ','.join((_TRACK_ID, _TRACK_PATH,
    *(_bounded_text(field, 4 * 256) for field in ('title', 'artist', 'album')),
    "CASE WHEN typeof(duration)='integer' THEN duration END AS duration"))


class MusicLibrary:
    def __init__(self, path):
        self._storage = PrivateStorageIdentity(path)
        self.db = sqlite3.connect(self._storage.path, timeout=0.2, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        try:
            self._storage.check()
            self.db.execute('PRAGMA trusted_schema=OFF')
            # Existing libraries need no writer lock. For creation/migration,
            # release the read snapshot and revalidate under the writer lock.
            for write in (False, True):
                with self.transaction(write=write):
                    version = self.db.execute('PRAGMA user_version').fetchone()[0]
                    objects = self.db.execute("SELECT type,name,sql FROM sqlite_master WHERE name NOT GLOB 'sqlite_*' LIMIT 3").fetchall()
                    def matches(expected):
                        return len(objects) == len(expected) and all(
                            obj['type'] == 'table' and obj['name'] in expected
                            and ' '.join((obj['sql'] or '').split()) == ' '.join(expected[obj['name']].split())
                            for obj in objects)
                    if version == 2 and matches({'tracks': SCHEMA, 'playlists': PLAYLIST_SCHEMA}):
                        break
                    if version == 0 and not objects:
                        if write:
                            self.db.execute(SCHEMA)
                    elif version != 1 or not matches({'tracks': SCHEMA}):
                        raise ValueError('unsupported-schema')
                    if write:
                        self.db.execute(PLAYLIST_SCHEMA)
                        self.db.execute('PRAGMA user_version=2')
        except BaseException:
            self.db.close()
            raise

    @contextmanager
    def transaction(self, *, write=True):
        self._storage.check()
        self.db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        try:
            yield
            self._storage.check()
            self.db.execute('COMMIT')
            self._storage.check()
        except BaseException:
            if self.db.in_transaction:
                self.db.execute('ROLLBACK')
            raise

    def close(self):
        self.db.close()

    def add(self, rows, limit=MAX_BATCH):
        if len(rows) > min(limit, MAX_FOLDER_TRACKS):
            raise ValueError('batch-limit')
        with self.transaction():
            count = self.db.execute('SELECT count(*) FROM tracks').fetchone()[0]
            for row in rows:
                _validate_observation(row)
                values = tuple(row[k] for k in ('identity', 'title', 'artist', 'album', 'duration', 'art'))
                # Compare in SQLite without returning the stored artwork to
                # Python. A repeat import need not construct a new row.
                old = self.db.execute(
                    'SELECT id,(identity,title,artist,album,duration,art) IS (?,?,?,?,?,?) AS unchanged '
                    'FROM tracks WHERE path=?', (*values, row['path'])).fetchone()
                if old is None:
                    if count >= MAX_TRACKS:
                        raise ValueError('library-limit')
                    count += 1
                    self.db.execute('INSERT INTO tracks VALUES (?,?,?,?,?,?,?,?)',
                                    (uuid.uuid4().hex, row['path'], *values))
                elif not old['unchanged']:
                    self.db.execute('UPDATE tracks SET identity=?,title=?,artist=?,album=?,duration=?,art=? WHERE id=?',
                                    (*values, old['id']))

            # Recheck all observations before committing the batch.
            for row in rows:
                _validate_observation(row)

    def rows(self):
        self._storage.check()
        rows = [dict(row) for row in self.db.execute('SELECT ' + _TRACK_METADATA + ',length(art)>0 AS hasArt FROM tracks LIMIT ?', (MAX_TRACKS + 1,))]
        if len(rows) > MAX_TRACKS:
            raise ValueError('library-limit')
        if any(row[field] is None for row in rows
               for field in ('id', 'path', 'title', 'artist', 'album', 'duration')):
            raise ValueError('invalid-track')
        # The path is a tie-breaker only. For large libraries with long
        # non-ASCII paths, normalize it only inside equal metadata groups.
        sample = rows[:32] if len(rows) >= 128 else ()
        if sample and sum(len(row['path']) >= 128 and not row['path'].isascii()
                          for row in sample) >= 16:
            shared_key = cache_key(search_key)
            keyed = [((shared_key(row['artist']), shared_key(row['album']), search_key(row['title'])), row)
                     for row in rows]
            keyed.sort(key=itemgetter(0))
            result = []
            for _, group in groupby(keyed, key=itemgetter(0)):
                items = [pair[1] for pair in group]
                if len(items) > 1:
                    items.sort(key=lambda row: search_key(row['path']))
                result.extend(items)
        else:
            metadata = [row[k] for row in sample for k in ('artist', 'album')]
            shared_key = (cache_key(search_key) if metadata and len(set(metadata)) <= 48
                          and sum(not value.isascii() for value in metadata) >= 32 else search_key)
            rows.sort(key=lambda row: (shared_key(row['artist']), shared_key(row['album']),
                                       search_key(row['title']), search_key(row['path'])))
            result = rows
        self._storage.check()
        return result

    def snapshot(self):
        """Read tracks and playlists in one SQLite observation, without a writer lock."""
        self._storage.check()
        self.db.execute('SAVEPOINT music_snapshot')
        try:
            tracks = self.rows()
            result = tracks, self._playlist_snapshot({row['id'] for row in tracks})[0]
        finally:
            # This savepoint is read-only and can nest inside a caller's
            # transaction. Never commit or roll back that outer transaction.
            self.db.execute('RELEASE music_snapshot')
        self._storage.check()
        return result

    def source(self, track_id):
        self._storage.check()
        # Artwork is optional; do not materialize an oversized or mistyped
        # stored value in Python, or let a corrupt thumbnail block playback.
        row = self.db.execute("SELECT " + _TRACK_PATH + "," + _TRACK_IDENTITY + ",CASE WHEN typeof(art)='blob' AND length(art)<=65536 "
                              "THEN art ELSE X'' END AS art FROM tracks WHERE id=?", (track_id,)).fetchone()
        if row is None:
            raise ValueError('missing-track')
        if row['path'] is None or row['identity'] is None:
            raise ValueError('invalid-track')
        path = Path(row['path'])
        observed = fingerprint(path.lstat())
        # Older databases stored four fields. Preserve playback compatibility
        # without silently upgrading metadata; reimport establishes ctime.
        if row['identity'] not in (observed, observed.rsplit(':', 1)[0]):
            raise ValueError('changed-file')
        self._storage.check()
        return str(path), row['art']

    def remove(self, track_id):
        with self.transaction():
            if self.db.execute('DELETE FROM tracks WHERE id=?', (track_id,)).rowcount != 1:
                raise ValueError('missing-track')


    def playlists(self):
        return self._playlist_snapshot()[0]

    def _playlist_snapshot(self, existing=None):
        self._storage.check()
        # Bound each value before SQLite materializes it in Python. A corrupt
        # row must not allocate arbitrarily large strings or BLOBs in a view.
        rows = [dict(row) for row in self.db.execute(
            "SELECT CASE WHEN typeof(id)='text' AND length(CAST(id AS BLOB))<=32 THEN id END AS id, "
            "CASE WHEN typeof(name)='text' AND length(CAST(name AS BLOB))<=320 THEN name END AS name, "
            "CASE WHEN typeof(trackIds)='text' AND length(CAST(trackIds AS BLOB))<=? THEN trackIds END AS trackIds "
            "FROM playlists LIMIT ?", (MAX_TRACKS * 36 + 2, MAX_PLAYLISTS + 1))]
        if len(rows) > MAX_PLAYLISTS:
            raise ValueError('playlist-limit')
        if existing is None:
            existing = {row['id'] for row in self.db.execute('SELECT ' + _TRACK_ID + ' FROM tracks LIMIT ?', (MAX_TRACKS + 1,))}
        if len(existing) > MAX_TRACKS:
            raise ValueError('library-limit')
        if None in existing:
            raise ValueError('invalid-track')
        # Only validated IDs from this snapshot, capped at the library size.
        validated = set()
        valid_id = re.compile(r'[0-9a-f]{32}').fullmatch
        for row in rows:
            if (any(row[key] is None for key in ('id', 'name', 'trackIds'))
                    or len(row['name']) > 80):
                raise ValueError('invalid-playlist')
            try:
                ids = json.loads(row['trackIds'])
            except (ValueError, RecursionError) as error:
                raise ValueError('invalid-playlist') from error
            if type(ids) is not list or len(ids) > MAX_TRACKS:
                raise ValueError('invalid-playlist')
            seen, kept = set(), []
            for i in ids:
                if type(i) is not str or i in seen:
                    raise ValueError('invalid-playlist')
                if i not in validated:
                    if not valid_id(i):
                        raise ValueError('invalid-playlist')
                    if len(validated) < MAX_TRACKS:
                        validated.add(i)
                seen.add(i)
                if i in existing:
                    kept.append(i)
            row['trackIds'] = kept
        result = sorted(rows, key=lambda row: search_key(row['name'])), existing
        self._storage.check()
        return result

    def save_playlist(self, name, ids):
        if (type(name) is not str or not 0 < len(name.strip()) <= 80
                or any(not c.isprintable() for c in name) or type(ids) is not list
                or not 0 < len(ids) <= MAX_TRACKS
                or any(type(i) is not str or not re.fullmatch(r'[0-9a-f]{32}', i) for i in ids)
                or len(set(ids)) != len(ids)):
            raise ValueError('invalid-playlist')
        name = name.strip()
        with self.transaction():
            existing, known = self._playlist_snapshot()
            if len(existing) >= MAX_PLAYLISTS:
                raise ValueError('playlist-limit')
            if any(search_key(row['name']) == search_key(name) for row in existing):
                raise ValueError('duplicate-playlist')
            if not set(ids) <= known:
                raise ValueError('missing-track')
            self.db.execute('INSERT INTO playlists VALUES (?,?,?)', (uuid.uuid4().hex, name, json.dumps(ids)))

    def update_playlist(self, playlist_id, expected_name, expected_ids, name, ids=None):
        if (type(name) is not str or not 0 < len(name.strip()) <= 80
                or any(not c.isprintable() for c in name)):
            raise ValueError('invalid-playlist')
        name = name.strip()
        if ids is not None and (type(ids) is not list or not 0 < len(ids) <= MAX_TRACKS
                or any(type(i) is not str or not re.fullmatch(r'[0-9a-f]{32}', i) for i in ids)
                or len(set(ids)) != len(ids)):
            raise ValueError('invalid-playlist')
        with self.transaction():
            existing, known = self._playlist_snapshot()
            current = next((r for r in existing if r['id'] == playlist_id), None)
            if current is None or current['name'] != expected_name or current['trackIds'] != expected_ids:
                raise ValueError('conflict')
            if any(r['id'] != playlist_id and search_key(r['name']) == search_key(name) for r in existing):
                raise ValueError('duplicate-playlist')
            if ids is None:
                self.db.execute('UPDATE playlists SET name=? WHERE id=?', (name, playlist_id))
            else:
                if not set(ids) <= known:
                    raise ValueError('missing-track')
                self.db.execute('UPDATE playlists SET name=?,trackIds=? WHERE id=?', (name, json.dumps(ids), playlist_id))

    def remove_playlist(self, playlist_id, expected_name, expected_ids):
        with self.transaction():
            current = next((row for row in self.playlists() if row['id'] == playlist_id), None)
            if current is None or current['name'] != expected_name or current['trackIds'] != expected_ids:
                raise ValueError('conflict')
            self.db.execute('DELETE FROM playlists WHERE id=?', (playlist_id,))
