"""Private local music library and bounded embedded-art extraction."""
from contextlib import contextmanager
from io import BytesIO
import math
import os
from pathlib import Path
import sqlite3
import stat
import uuid

import mutagen
from PIL import Image
from .notes_store import private_path, search_key

MAX_TRACKS = 1000
MAX_BATCH = 32
MAX_FILE = 256 * 1024 * 1024
MAX_ART = 4 * 1024 * 1024
SUFFIXES = {'.mp3', '.flac', '.m4a', '.ogg', '.opus', '.wav'}
SCHEMA = '''CREATE TABLE tracks (
    id TEXT PRIMARY KEY NOT NULL, path TEXT UNIQUE NOT NULL, identity TEXT NOT NULL,
    title TEXT NOT NULL, artist TEXT NOT NULL, album TEXT NOT NULL,
    duration INTEGER NOT NULL, art BLOB NOT NULL
)'''


def data_path():
    configured = os.environ.get('XDG_DATA_HOME', '')
    root = Path(configured) if configured and Path(configured).is_absolute() else Path.home() / '.local/share'
    return root / 'marshmallow' / 'music' / 'library.sqlite3'


def fingerprint(info):
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_FILE:
        raise ValueError('file-type')
    return ':'.join(str(v) for v in (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns))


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


def inspect_track(value):
    path = Path(value)
    if not path.is_absolute() or path.suffix.lower() not in SUFFIXES:
        raise ValueError('file-type')
    before = fingerprint(path.lstat())
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, 'rb') as stream:
        if fingerprint(os.fstat(stream.fileno())) != before:
            raise ValueError('changed-file')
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
               'duration': round(length * 1000), 'art': thumbnail(art)}
        if fingerprint(os.fstat(stream.fileno())) != before:
            raise ValueError('changed-file')
    return row


def inspect_batch(paths):
    if not paths or len(paths) > MAX_BATCH:
        raise ValueError('batch-limit')
    rows, skipped = [], 0
    for path in dict.fromkeys(paths):
        try:
            rows.append(inspect_track(path))
        except (OSError, ValueError, mutagen.MutagenError, OverflowError):
            skipped += 1
    return rows, skipped


class MusicLibrary:
    def __init__(self, path):
        self.db = sqlite3.connect(private_path(path), timeout=0.2, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        try:
            self.db.execute('PRAGMA trusted_schema=OFF')
            with self.transaction():
                version = self.db.execute('PRAGMA user_version').fetchone()[0]
                objects = self.db.execute("SELECT type,name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
                if version == 0 and not objects:
                    self.db.execute(SCHEMA)
                    self.db.execute('PRAGMA user_version=1')
                elif (version != 1 or len(objects) != 1 or objects[0]['type'] != 'table' or objects[0]['name'] != 'tracks'
                      or ' '.join((objects[0]['sql'] or '').split()) != ' '.join(SCHEMA.split())):
                    raise ValueError('unsupported-schema')
        except BaseException:
            self.db.close()
            raise

    @contextmanager
    def transaction(self):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            yield
            self.db.execute('COMMIT')
        except BaseException:
            if self.db.in_transaction:
                self.db.execute('ROLLBACK')
            raise

    def close(self):
        self.db.close()

    def add(self, rows):
        if len(rows) > MAX_BATCH:
            raise ValueError('batch-limit')
        with self.transaction():
            count = self.db.execute('SELECT count(*) FROM tracks').fetchone()[0]
            for row in rows:
                old = self.db.execute('SELECT id FROM tracks WHERE path=?', (row['path'],)).fetchone()
                if old is None:
                    if count >= MAX_TRACKS:
                        raise ValueError('library-limit')
                    count += 1
                self.db.execute('INSERT INTO tracks VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET identity=excluded.identity,title=excluded.title,artist=excluded.artist,album=excluded.album,duration=excluded.duration,art=excluded.art',
                                (old['id'] if old else uuid.uuid4().hex, *(row[k] for k in ('path', 'identity', 'title', 'artist', 'album', 'duration', 'art'))))

    def rows(self):
        rows = [dict(row) for row in self.db.execute('SELECT id,path,title,artist,album,duration,length(art)>0 AS hasArt FROM tracks LIMIT ?', (MAX_TRACKS + 1,))]
        if len(rows) > MAX_TRACKS:
            raise ValueError('library-limit')
        return sorted(rows, key=lambda row: tuple(search_key(row[k]) for k in ('artist', 'album', 'title', 'path')))

    def source(self, track_id):
        row = self.db.execute('SELECT path,identity,art FROM tracks WHERE id=?', (track_id,)).fetchone()
        if row is None:
            raise ValueError('missing-track')
        path = Path(row['path'])
        if fingerprint(path.lstat()) != row['identity']:
            raise ValueError('changed-file')
        return str(path), row['art']

    def remove(self, track_id):
        with self.transaction():
            if self.db.execute('DELETE FROM tracks WHERE id=?', (track_id,)).rowcount != 1:
                raise ValueError('missing-track')
