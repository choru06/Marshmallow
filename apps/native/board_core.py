"""Local reference boards with bounded, independent image previews."""
from contextlib import contextmanager
from io import BytesIO
import os
import math
from pathlib import Path
import re
import sqlite3
import stat
import uuid
from PIL import Image, ImageOps
from .notes_store import private_path, search_key

MAX_BOARDS = 32
MAX_CARDS = 64
MAX_BATCH = 16
MAX_FILE = 32 * 1024 * 1024
MAX_PREVIEW = 128 * 1024
WORLD = 4096
SCHEMAS = {
    'boards': 'CREATE TABLE boards (id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL)',
    'cards': '''CREATE TABLE cards (id TEXT PRIMARY KEY NOT NULL, board TEXT NOT NULL,
        revision INTEGER NOT NULL, name TEXT NOT NULL, groupName TEXT NOT NULL,
        x INTEGER NOT NULL, y INTEGER NOT NULL, size INTEGER NOT NULL,
        preview BLOB NOT NULL, FOREIGN KEY(board) REFERENCES boards(id))''',
}


def data_path():
    configured = os.environ.get('XDG_DATA_HOME', '')
    root = Path(configured) if configured and Path(configured).is_absolute() else Path.home() / '.local/share'
    return root / 'marshmallow' / 'reference' / 'boards.sqlite3'


def label(value, limit, empty=False):
    if type(value) is not str or len(value) > limit or any(not c.isprintable() for c in value):
        raise ValueError('invalid-name')
    value = value.strip()
    if not value and not empty:
        raise ValueError('invalid-name')
    return value


def identity(value):
    if type(value) is not str or not re.fullmatch(r'[0-9a-f]{32}', value):
        raise ValueError('invalid-id')
    return value


def fingerprint(info):
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_FILE:
        raise ValueError('invalid-file')
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def preview_file(value):
    path = Path(value)
    if not path.is_absolute() or path.suffix.lower() not in {'.png', '.jpg', '.jpeg', '.webp'}:
        raise ValueError('invalid-file')
    before = fingerprint(path.lstat())
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, 'rb') as stream:
        if fingerprint(os.fstat(stream.fileno())) != before:
            raise ValueError('changed-file')
        raw = stream.read(MAX_FILE + 1)
        if len(raw) != before[2] or fingerprint(os.fstat(stream.fileno())) != before:
            raise ValueError('changed-file')
    with Image.open(BytesIO(raw), formats=['PNG', 'JPEG', 'WEBP']) as image:
        if max(image.size) > 8192 or image.width * image.height > 32_000_000 or getattr(image, 'is_animated', False):
            raise ValueError('image-limit')
        image = ImageOps.exif_transpose(image)
        image.thumbnail((512, 512))
        rgba = image.convert('RGBA')
        flattened = Image.new('RGB', rgba.size, 'white')
        flattened.paste(rgba, mask=rgba.getchannel('A'))
        output = BytesIO()
        flattened.save(output, 'JPEG', quality=78)
        if len(output.getvalue()) > MAX_PREVIEW:
            raise ValueError('image-limit')
        return label(path.name, 256), output.getvalue()


def inspect_batch(paths):
    if not 0 < len(paths) <= MAX_BATCH:
        raise ValueError('batch-limit')
    rows, skipped = [], 0
    for path in dict.fromkeys(paths):
        try:
            rows.append(preview_file(path))
        except (OSError, ValueError, Image.DecompressionBombError):
            skipped += 1
    return rows, skipped


def geometry(x, y, size):
    if any(type(v) is not int for v in (x, y, size)) or not 120 <= size <= 720 or not 0 <= x <= WORLD-size or not 0 <= y <= WORLD-size:
        raise ValueError('invalid-geometry')


def _compact_layout(rows, order, mode, gap, margin):
    """Fallback to actual card sizes; preserve the existing reading order."""
    sizes = [rows[i]['size'] for i in order]
    limit = WORLD - 2*margin
    positions = [None] * len(rows)
    if mode != 'grid':
        if sum(sizes) + gap*(len(sizes)-1) > limit:
            raise ValueError('layout-too-large')
        offset = margin
        for i, size in zip(order, sizes):
            positions[i] = (offset, margin) if mode == 'horizontal' else (margin, offset)
            offset += size + gap
        return positions

    # Partition the ordered cards into shelves. Dynamic programming finds
    # the minimum height of any contiguous shelf arrangement for each width.
    # Try compact widths first, then the full canvas; at most 64**2 per width.
    candidates = []
    for width in (limit//2, limit*3//4, limit):
        count = len(sizes)
        height = [math.inf] * (count+1)
        height[count] = 0
        ends = [0] * count
        for start in range(count-1, -1, -1):
            used = -gap
            tallest = 0
            for end in range(start, count):
                used += gap + sizes[end]
                if used > width:
                    break
                tallest = max(tallest, sizes[end])
                cost = tallest + (gap + height[end+1] if end+1 < count else 0)
                if cost < height[start]:
                    height[start], ends[start] = cost, end+1
        if height[0] > limit:
            continue
        arranged = [None] * count
        y, start, used_width = margin, 0, 0
        while start < count:
            end = ends[start]
            x = margin
            for ordinal in range(start, end):
                arranged[order[ordinal]] = (x, y)
                x += sizes[ordinal] + gap
            used_width = max(used_width, x-margin-gap)
            y += max(sizes[start:end]) + gap
            start = end
        # Prefer a balanced grid rather than always using the widest shelf.
        candidates.append((max(used_width, height[0]), abs(used_width-height[0]), arranged))
    if not candidates:
        raise ValueError('layout-too-large')
    return min(candidates, key=lambda item: item[:2])[2]


def layout_positions(rows, mode, dx=0, dy=0):
    """Compute positions without mutating cards, preserving their size and identity."""
    if not rows or len(rows) > MAX_CARDS:
        raise ValueError('layout-empty')
    for row in rows:
        geometry(row['x'], row['y'], row['size'])
    if mode == 'move':
        if type(dx) is not int or type(dy) is not int or max(abs(dx), abs(dy)) > WORLD:
            raise ValueError('invalid-layout')
        dx = max(-min(r['x'] for r in rows), min(WORLD-max(r['x']+r['size'] for r in rows), dx))
        dy = max(-min(r['y'] for r in rows), min(WORLD-max(r['y']+r['size'] for r in rows), dy))
        return [(r['x']+dx, r['y']+dy) for r in rows]
    if mode == 'left':
        left = min(r['x'] for r in rows)
        return [(left, r['y']) for r in rows]
    if mode == 'top':
        top = min(r['y'] for r in rows)
        return [(r['x'], top) for r in rows]
    if mode not in ('grid', 'horizontal', 'vertical'):
        raise ValueError('invalid-layout')
    gap, margin = 24, 32
    cell = max(r['size'] for r in rows) + gap
    max_columns = (WORLD - 2*margin + gap) // cell
    if mode == 'horizontal':
        columns = len(rows)
    elif mode == 'vertical':
        columns = 1
    else:
        columns = min(max_columns, max(1, math.ceil(math.sqrt(len(rows)))))
        # A square grid may exceed the finite canvas; widen until it fits.
        while columns < max_columns and math.ceil(len(rows)/columns) > max_columns:
            columns += 1
    order = sorted(range(len(rows)), key=lambda i: (rows[i]['y'], rows[i]['x'], rows[i]['id']))
    if columns > max_columns or math.ceil(len(rows)/columns) > max_columns:
        positions = _compact_layout(rows, order, mode, gap, margin)
        for row, position in zip(rows, positions):
            geometry(*position, row['size'])
        return positions
    positions = [None] * len(rows)
    for ordinal, i in enumerate(order):
        positions[i] = margin + (ordinal % columns)*cell, margin + (ordinal//columns)*cell
        geometry(*positions[i], rows[i]['size'])
    return positions


class BoardStore:
    def __init__(self, path):
        self.db = sqlite3.connect(private_path(path), timeout=0.2, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        try:
            self.db.execute('PRAGMA trusted_schema=OFF')
            self.db.execute('PRAGMA foreign_keys=ON')
            with self.transaction():
                version = self.db.execute('PRAGMA user_version').fetchone()[0]
                objects = self.db.execute("SELECT type,name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
                if version == 0 and not objects:
                    for schema in SCHEMAS.values():
                        self.db.execute(schema)
                    self.db.execute('PRAGMA user_version=1')
                elif version != 1 or len(objects) != len(SCHEMAS) or any(
                        o['type'] != 'table' or o['name'] not in SCHEMAS or ' '.join(o['sql'].split()) != ' '.join(SCHEMAS[o['name']].split()) for o in objects):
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

    def boards(self):
        rows = [dict(r) for r in self.db.execute('SELECT * FROM boards ORDER BY name,id LIMIT ?', (MAX_BOARDS + 1,))]
        if len(rows) > MAX_BOARDS:
            raise ValueError('board-limit')
        return rows

    def create(self, name):
        name = label(name, 80)
        with self.transaction():
            rows = self.boards()
            if len(rows) >= MAX_BOARDS or any(search_key(r['name']) == search_key(name) for r in rows):
                raise ValueError('board-name-or-limit')
            board = uuid.uuid4().hex
            self.db.execute('INSERT INTO boards VALUES (?,?)', (board, name))
        return board

    def cards(self, board):
        identity(board)
        rows = [dict(r) for r in self.db.execute('SELECT * FROM cards WHERE board=? ORDER BY rowid LIMIT ?', (board, MAX_CARDS + 1))]
        if len(rows) > MAX_CARDS or any(len(r['preview']) > MAX_PREVIEW for r in rows):
            raise ValueError('card-limit')
        return rows

    def add(self, board, rows):
        identity(board)
        if len(rows) > MAX_BATCH:
            raise ValueError('batch-limit')
        with self.transaction():
            if not self.db.execute('SELECT 1 FROM boards WHERE id=?', (board,)).fetchone():
                raise ValueError('missing-board')
            existing = self.cards(board)
            if len(existing) + len(rows) > MAX_CARDS:
                raise ValueError('card-limit')
            used = {(r['x'], r['y']) for r in existing}
            for name, preview in rows:
                if not 0 < len(preview) <= MAX_PREVIEW:
                    raise ValueError('image-limit')
                x, y = next((x, y) for y in range(32, WORLD-240, 264) for x in range(32, WORLD-240, 264) if (x, y) not in used)
                used.add((x, y))
                self.db.execute('INSERT INTO cards VALUES (?,?,1,?,?,?,?,?,?)',
                                (uuid.uuid4().hex, board, label(name, 256), '', x, y, 240, preview))

    def edit(self, board, card, revision, x, y, size, group):
        identity(board)
        identity(card)
        geometry(x, y, size)
        group = label(group, 80, True)
        if type(revision) is not int or not 1 <= revision < 2**53-1:
            raise ValueError('invalid-revision')
        with self.transaction():
            if self.db.execute('UPDATE cards SET revision=revision+1,x=?,y=?,size=?,groupName=? WHERE board=? AND id=? AND revision=?',
                               (x, y, size, group, board, card, revision)).rowcount != 1:
                raise ValueError('conflict')

    def remove(self, board, card, revision):
        identity(board)
        identity(card)
        if type(revision) is not int or not 1 <= revision < 2**53-1:
            raise ValueError('invalid-revision')
        with self.transaction():
            if self.db.execute('DELETE FROM cards WHERE board=? AND id=? AND revision=?', (board, card, revision)).rowcount != 1:
                raise ValueError('conflict')

    def rename(self, board, previous, name):
        identity(board)
        previous, name = label(previous, 80), label(name, 80)
        with self.transaction():
            rows = self.boards()
            if not any(r['id'] == board and r['name'] == previous for r in rows):
                raise ValueError('conflict')
            if any(r['id'] != board and search_key(r['name']) == search_key(name) for r in rows):
                raise ValueError('board-name-or-limit')
            self.db.execute('UPDATE boards SET name=? WHERE id=?', (name, board))

    def _layout_rows(self, board, expected):
        identity(board)
        if not 0 < len(expected) <= MAX_CARDS:
            raise ValueError('layout-empty')
        rows, seen = [], set()
        for card, revision in expected:
            identity(card)
            if card in seen or type(revision) is not int or not 1 <= revision < 2**53-1:
                raise ValueError('invalid-layout')
            seen.add(card)
            row = self.db.execute(
                'SELECT id,revision,x,y,size FROM cards WHERE board=? AND id=? AND revision=?',
                (board, card, revision)).fetchone()
            if row is None:
                raise ValueError('conflict')
            rows.append(dict(row))
        return rows

    def _apply_positions(self, board, rows, positions):
        # Validate every destination before any write; caller owns transaction.
        for row, (x, y) in zip(rows, positions, strict=True):
            geometry(x, y, row['size'])
        undo = []
        for row, (x, y) in zip(rows, positions, strict=True):
            if (x, y) == (row['x'], row['y']):
                continue
            updated = self.db.execute(
                'UPDATE cards SET revision=revision+1,x=?,y=? WHERE board=? AND id=? AND revision=?',
                (x, y, board, row['id'], row['revision']))
            if updated.rowcount != 1:
                raise ValueError('conflict')
            undo.append((row['id'], row['revision']+1, row['x'], row['y']))
        return tuple(undo)

    def arrange(self, board, expected, mode, dx=0, dy=0):
        with self.transaction():
            rows = self._layout_rows(board, expected)
            positions = layout_positions(rows, mode, dx, dy)
            return self._apply_positions(board, rows, positions)

    def restore_layout(self, board, undo):
        with self.transaction():
            rows = self._layout_rows(board, [(card, revision) for card, revision, _, _ in undo])
            return self._apply_positions(board, rows, [(x, y) for _, _, x, y in undo])

    def remove_board(self, board):
        identity(board)
        with self.transaction():
            if self.db.execute('SELECT 1 FROM cards WHERE board=?', (board,)).fetchone():
                raise ValueError('board-not-empty')
            if self.db.execute('DELETE FROM boards WHERE id=?', (board,)).rowcount != 1:
                raise ValueError('missing-board')
