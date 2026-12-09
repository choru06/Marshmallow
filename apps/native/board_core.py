"""Local reference boards with bounded, independent image previews."""
from bisect import bisect_left, bisect_right
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from threading import Condition
from io import BytesIO
import os
import math
from pathlib import Path
import re
import sqlite3
import stat
import uuid
from PIL import Image, ImageOps
from .notes_store import PrivateStorageIdentity, search_key
from .files_preview import PreviewPathChanged, file_identity, verified_file

MAX_BOARDS = 32
MAX_CARDS = 64
MAX_BATCH = 16
MAX_FILE = 32 * 1024 * 1024
MAX_PREVIEW = 128 * 1024
# Bound SQLite's materialized records, including corrupt on-disk fields.
# Keep cards() compatible with legacy TEXT previews of up to MAX_PREVIEW
# code points (four UTF-8 bytes each), plus metadata and record overhead.
MAX_BOARD_ROW_BYTES = 4 * (MAX_PREVIEW + 32 + 32 + 256 + 80) + 1024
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
    return file_identity(info)


class _DecodeBudget:
    """Per-batch admission for full-resolution image decoding."""
    def __init__(self):
        self.condition = Condition()
        self.used = 0

    @contextmanager
    def reserve(self, pixels):
        with self.condition:
            self.condition.wait_for(lambda: self.used + pixels <= 32_000_000)
            self.used += pixels
        try:
            yield
        finally:
            with self.condition:
                self.used -= pixels
                self.condition.notify_all()


def encode_preview(raw, *, _budget=None):
    with Image.open(BytesIO(raw), formats=['PNG', 'JPEG', 'WEBP']) as image:
        if max(image.size) > 8192 or image.width * image.height > 32_000_000 or getattr(image, 'is_animated', False):
            raise ValueError('image-limit')
        # Reserve decoded pixel capacity until the image is closed. The caller
        # holds the compressed bytes separately (at most two bounded inputs).
        with (_budget.reserve(image.width * image.height) if _budget else nullcontext()):
            try:
                ImageOps.exif_transpose(image, in_place=True)
                image.thumbnail((512, 512))
                rgba = image.convert('RGBA')
                flattened = Image.new('RGB', rgba.size, 'white')
                flattened.paste(rgba, mask=rgba.getchannel('A'))
                output = BytesIO()
                flattened.save(output, 'JPEG', quality=78)
                result = output.getvalue()
                if len(result) > MAX_PREVIEW:
                    raise ValueError('image-limit')
                return result
            finally:
                image.close()


def preview_file(value, *, _budget=None):
    path = Path(value)
    if not path.is_absolute() or path.suffix.lower() not in {'.png', '.jpg', '.jpeg', '.webp'}:
        raise ValueError('invalid-file')
    before = fingerprint(path.lstat())
    # verified_file pins the inode before opening it for content, so a
    # replacement device or FIFO is never opened. It rechecks the file and the
    # selected pathname (including renamed ancestors) after encoding.
    try:
        with verified_file(path, before) as (fd, _):
            # Budget the read by the observed size, not the MAX_FILE allowance.
            with os.fdopen(fd, 'rb', closefd=False) as stream:
                raw = stream.read(before[2] + 1)
            if len(raw) != before[2] or file_identity(os.fstat(fd)) != before:
                raise ValueError('changed-file')
            preview = (encode_preview(raw) if _budget is None
                       else encode_preview(raw, _budget=_budget))
    except PreviewPathChanged as error:
        raise ValueError('changed-file') from error
    return label(path.name, 256), preview


def inspect_batch(paths):
    if not 0 < len(paths) <= MAX_BATCH:
        raise ValueError('batch-limit')
    unique = tuple(dict.fromkeys(paths))
    budget = _DecodeBudget() if len(unique) > 1 else None

    def inspect(path):
        try:
            return preview_file(path, _budget=budget)
        except (OSError, ValueError, Image.DecompressionBombError):
            return None

    if budget is None:
        results = [inspect(unique[0])]
    else:
        # Separate files have no shared decoder or database transaction.
        # map preserves input order; at most two decodes and reads are live.
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix='mallow-image') as pool:
            results = list(pool.map(inspect, unique))
    rows = [row for row in results if row is not None]
    return rows, len(results) - len(rows)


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
    if mode in ('right', 'center-x', 'bottom', 'center-y', 'distribute-x', 'distribute-y'):
        axis = 'x' if mode in ('right', 'center-x', 'distribute-x') else 'y'
        other = 'y' if axis == 'x' else 'x'
        low = min(r[axis] for r in rows)
        high = max(r[axis] + r['size'] for r in rows)
        if mode in ('right', 'bottom'):
            offsets = [high - r['size'] for r in rows]
        elif mode in ('center-x', 'center-y'):
            # Integer canvas coordinates: mixed odd/even sizes may differ
            # by half a pixel at the center. Never resize a card to fix it.
            offsets = [(low + high - r['size']) // 2 for r in rows]
        else:
            if len(rows) < 3:
                raise ValueError('layout-needs-three')
            free = high - low - sum(r['size'] for r in rows)
            if free < 0:
                raise ValueError('layout-insufficient-span')
            # Distribute edge-to-edge gaps inside the original selection
            # bounds. Remainder pixels are allocated deterministically.
            order = sorted(range(len(rows)), key=lambda i: (rows[i][axis], rows[i][other], rows[i]['id']))
            offsets = [0] * len(rows)
            used = low
            for ordinal, i in enumerate(order):
                offsets[i] = used + free * ordinal // (len(rows) - 1)
                used += rows[i]['size']
        return [(offset, row['y']) if axis == 'x' else (row['x'], offset)
                for row, offset in zip(rows, offsets, strict=True)]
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


def _blocked_positions(xs, ys, occupied, size, gap):
    """One bit per candidate x, for each candidate y; exact open intervals."""
    blocked = [0] * len(ys)
    for ox, oy, side in occupied:
        left = bisect_right(xs, ox - size - gap)
        right = bisect_left(xs, ox + side + gap)
        if left >= right:
            continue
        mask = ((1 << (right - left)) - 1) << left
        top = bisect_right(ys, oy - size - gap)
        bottom = bisect_left(ys, oy + side + gap)
        for i in range(top, bottom):
            blocked[i] |= mask
    return blocked


def insertion_positions(existing, count):
    """Find nonoverlapping import positions without moving existing cards."""
    size, gap, margin = 240, 24, 32
    limit = WORLD - margin - size
    occupied = []
    for row in existing:
        x, y, side = row['x'], row['y'], row['size']
        geometry(x, y, side)
        occupied.append((x, y, side))

    # Preserve the established row-major rhythm whenever a grid slot fits.
    # On this grid a new size-240 card blocks exactly its own slot.
    grid = range(margin, limit + 1, size + gap)
    blocked = _blocked_positions(grid, grid, occupied, size, gap)
    full = (1 << len(grid)) - 1
    positions = []
    grid_y = 0
    for _ in range(count):
        position = None
        while grid_y < len(grid):
            free = full & ~blocked[grid_y]
            if free:
                bit = free & -free
                position = (grid[bit.bit_length() - 1], grid[grid_y])
                blocked[grid_y] |= bit
                break
            grid_y += 1
        if position is None:
            # Grid exhausted. Search the same edge coordinates and same
            # row-major order, but mark all forbidden intervals in advance.
            xs = sorted({margin, *(x + side + gap for x, _, side in occupied
                                    if margin <= x + side + gap <= limit)})
            ys = sorted({margin, *(y + side + gap for _, y, side in occupied
                                    if margin <= y + side + gap <= limit)})
            mask = (1 << len(xs)) - 1
            for y, used in zip(ys, _blocked_positions(xs, ys, occupied, size, gap)):
                free = mask & ~used
                if free:
                    position = (xs[(free & -free).bit_length() - 1], y)
                    break
        if position is None:
            raise ValueError('board-space')
        positions.append(position)
        occupied.append((*position, size))
    return positions


class BoardStore:
    def __init__(self, path):
        self._storage = PrivateStorageIdentity(path)
        self.db = sqlite3.connect(self._storage.path, timeout=0.2, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        try:
            self.db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_BOARD_ROW_BYTES)
            self.db.execute('PRAGMA trusted_schema=OFF')
            self.db.execute('PRAGMA foreign_keys=ON')
            # A current database needs only a read snapshot. Acquire a
            # writer lock only to initialize and revalidate after the gap.
            for write in (False, True):
                with self.transaction(write=write):
                    version = self.db.execute('PRAGMA user_version').fetchone()[0]
                    objects = self.db.execute(
                        "SELECT type,name,sql FROM sqlite_master WHERE name NOT GLOB 'sqlite_*' LIMIT ?",
                        (len(SCHEMAS) + 1,)).fetchall()
                    if version == 1 and len(objects) == len(SCHEMAS) and all(
                            o['type'] == 'table' and o['name'] in SCHEMAS
                            and ' '.join((o['sql'] or '').split()) == ' '.join(SCHEMAS[o['name']].split())
                            for o in objects):
                        break
                    if version != 0 or objects:
                        raise ValueError('unsupported-schema')
                    if write:
                        for schema in SCHEMAS.values():
                            self.db.execute(schema)
                        self.db.execute('PRAGMA user_version=1')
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

    def boards(self):
        self._storage.check()
        rows = [dict(r) for r in self.db.execute('SELECT * FROM boards ORDER BY name,id LIMIT ?', (MAX_BOARDS + 1,))]
        if len(rows) > MAX_BOARDS:
            raise ValueError('board-limit')
        self._storage.check()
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
        self._storage.check()
        rows = [dict(r) for r in self.db.execute('SELECT * FROM cards WHERE board=? ORDER BY rowid LIMIT ?', (board, MAX_CARDS + 1))]
        if len(rows) > MAX_CARDS or any(len(r['preview']) > MAX_PREVIEW for r in rows):
            raise ValueError('card-limit')
        self._storage.check()
        return rows

    def _card_metadata(self, board):
        """Card rows with preview type and size, without loading the payloads."""
        rows = [dict(r) for r in self.db.execute(
            'SELECT id,board,revision,name,groupName,x,y,size,typeof(preview) AS previewType,'
            'length(preview) AS previewSize FROM cards WHERE board=? ORDER BY rowid LIMIT ?',
            (board, MAX_CARDS + 1))]
        if len(rows) > MAX_CARDS:
            raise ValueError('card-limit')
        return rows

    def card_snapshot(self, board, cached=(), version=None):
        """Read metadata and missing immutable previews in one read snapshot."""
        identity(board)
        with self.transaction(write=False):
            rows = self._card_metadata(board)
            # Observe data_version after the metadata SELECT established a
            # snapshot. External writes invalidate cached payloads; local
            # board edits do not change the immutable preview of a card ID.
            observed = self.db.execute('PRAGMA data_version').fetchone()[0]
            known = set(cached) if version == observed else set()
            sizes = {}
            for row in rows:
                kind, size = row.pop('previewType'), row.pop('previewSize')
                if kind != 'blob' or not 0 < size <= MAX_PREVIEW:
                    raise ValueError('card-limit')
                sizes[identity(row['id'])] = size
            missing = [card for card in sizes if card not in known]
            payloads = {}
            if missing:
                placeholders = ','.join('?' for _ in missing)
                payloads = dict(self.db.execute(
                    'SELECT id,preview FROM cards WHERE board=? AND id IN (' + placeholders + ')',
                    (board, *missing)))
                if set(payloads) != set(missing) or any(type(raw) is not bytes or len(raw) != sizes[card]
                                                        for card, raw in payloads.items()):
                    raise ValueError('card-limit')
        return rows, payloads, observed

    def add(self, board, rows):
        identity(board)
        if len(rows) > MAX_BATCH:
            raise ValueError('batch-limit')
        with self.transaction():
            if not self.db.execute('SELECT 1 FROM boards WHERE id=?', (board,)).fetchone():
                raise ValueError('missing-board')
            # Placing new cards does not need the existing image payloads.
            existing = self._card_metadata(board)
            if any(r['previewType'] != 'blob' for r in existing):
                # SQLite's dynamic typing permits legacy/corrupt non-BLOB rows.
                # Preserve cards()'s exact Python length/error semantics for them.
                existing = self.cards(board)
            elif any(r['previewSize'] > MAX_PREVIEW for r in existing):
                raise ValueError('card-limit')
            if len(existing) + len(rows) > MAX_CARDS:
                raise ValueError('card-limit')
            positions = insertion_positions(existing, len(rows))
            for (name, preview), (x, y) in zip(rows, positions):
                if not 0 < len(preview) <= MAX_PREVIEW:
                    raise ValueError('image-limit')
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
            if self.db.execute('UPDATE cards SET revision=revision+(x IS NOT ? OR y IS NOT ? OR size IS NOT ? OR groupName IS NOT ?),x=?,y=?,size=?,groupName=? WHERE board=? AND id=? AND revision=?',
                               (x, y, size, group, x, y, size, group, board, card, revision)).rowcount != 1:
                raise ValueError('conflict')

    def remove(self, board, card, revision):
        identity(board)
        identity(card)
        if type(revision) is not int or not 1 <= revision <= 2**53-1:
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
        revisions = {}
        for card, revision in expected:
            identity(card)
            if card in revisions or type(revision) is not int or not 1 <= revision < 2**53-1:
                raise ValueError('invalid-layout')
            revisions[card] = revision
        # One bounded read under the caller's writer transaction. Never
        # materialize preview BLOBs; restore the caller's selection order.
        placeholders = ','.join('?' for _ in revisions)
        observed = {row['id']: dict(row) for row in self.db.execute(
            'SELECT id,revision,x,y,size FROM cards WHERE board=? AND id IN (' + placeholders + ')',
            (board, *revisions))}
        if len(observed) != len(revisions) or any(
                observed[card]['revision'] != revision for card, revision in revisions.items()):
            raise ValueError('conflict')
        return [observed[card] for card in revisions]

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
