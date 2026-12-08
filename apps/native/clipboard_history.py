"""Bounded, session-only clipboard history. No platform or disk access."""
from dataclasses import dataclass
import hashlib
import unicodedata
import uuid

MAX_ITEMS = 40
MAX_PINNED = 16
MAX_TEXT = 32768
MAX_IMAGE = 1024 * 1024
MAX_BYTES = 8 * 1024 * 1024
SESSION_SECONDS = 900
SENSITIVE_MARKERS = frozenset({
    'application/x-kde-passwordmanagerhint', 'x-kde-passwordmanagerhint',
    'application/x-keepassxc', 'application/x-keepassxc-password',
    'org.nspasteboard.concealedtype', 'application/x-qt-windows-mime;value="excludeclipboardcontentfrommonitorprocessing"',
})


def sensitive(formats):
    return any(name.lower() in SENSITIVE_MARKERS for name in formats)


def fold(text):
    return unicodedata.normalize('NFC', text).casefold()


def transform_text(data, mode):
    if type(data) is not bytes or not 0 < len(data) <= MAX_TEXT:
        raise ValueError('text-limit')
    text = data.decode('utf-8')
    if mode == 'trim':
        result = text.strip()
    elif mode == 'single-line':
        result = ' '.join(text.split())
    elif mode == 'unique-lines':
        result = '\n'.join(dict.fromkeys(text.splitlines()))
    elif mode == 'upper':
        result = text.upper()
    elif mode == 'lower':
        result = text.lower()
    else:
        raise ValueError('invalid-transform')
    encoded = result.encode('utf-8')
    if not result.strip() or len(encoded) > MAX_TEXT:
        raise ValueError('text-limit')
    return result


@dataclass
class Entry:
    id: str
    kind: str
    data: bytes
    digest: bytes
    pinned: bool = False

    def summary(self):
        if self.kind == 'text':
            # Valid UTF-8 was checked on capture; 480 bytes cover 120 code points.
            text = self.data[:480].decode('utf-8', errors='ignore')
            return ''.join(c if c.isprintable() else ' ' for c in text[:120])
        return 'PNG 이미지'


class CaptureExpired(ValueError):
    """A retired capture; cleared reports expiry performed by this operation."""
    def __init__(self, cleared=False):
        super().__init__('session-expired')
        self.cleared = cleared


class History:
    def __init__(self, clock):
        self.clock = clock
        self.deadline = None
        self.generation = 0
        self.items = []

    def begin(self):
        self.expire()
        if self.deadline is None:
            self.deadline = self.clock() + SESSION_SECONDS

    def expire(self):
        if self.deadline is not None and self.clock() >= self.deadline:
            self.clear()
            return True
        return False

    def clear(self):
        self.items.clear()
        self.deadline = None
        self.generation += 1

    def _check_generation(self, generation):
        now = self.clock()
        expired = self.deadline is not None and now >= self.deadline
        if expired:
            self.clear()
        if generation != self.generation:
            raise CaptureExpired(expired)
        return now

    def add(self, kind, data, *, expected_generation=None):
        expired = self.expire()
        generation = self.generation if expected_generation is None else expected_generation
        if generation != self.generation:
            raise CaptureExpired(expired)
        if type(data) is not bytes or not data or kind not in ('text', 'image'):
            raise ValueError('invalid-data')
        if kind == 'text':
            if len(data) > MAX_TEXT or not data.decode('utf-8').strip():
                raise ValueError('text-limit')
        elif len(data) > MAX_IMAGE or not data.startswith(b'\x89PNG\r\n\x1a\n'):
            raise ValueError('image-limit')
        digest = hashlib.sha256(data).digest()
        old = next((e for e in self.items if e.kind == kind and e.digest == digest and e.data == data), None)
        if old is not None:
            self._check_generation(generation)
            self.items.remove(old)
            self.items.insert(0, old)
            return old.id
        keep = list(self.items)
        size = sum(len(e.data) for e in keep) + len(data)
        while len(keep) >= MAX_ITEMS or size > MAX_BYTES:
            index = next((i for i in range(len(keep)-1, -1, -1) if not keep[i].pinned), None)
            if index is None:
                self._check_generation(generation)
                raise ValueError('history-full')
            size -= len(keep.pop(index).data)
        entry = Entry(uuid.uuid4().hex, kind, data, digest)
        # Never commit a copied list or return an old ID after expiry/clear.
        now = self._check_generation(generation)
        if self.deadline is None:
            self.deadline = now + SESSION_SECONDS
        self.items = [entry] + keep
        return entry.id

    def get(self, entry_id):
        self.expire()
        return next((e for e in self.items if e.id == entry_id), None)

    def pin(self, entry_id, enabled):
        entry = self.get(entry_id)
        if entry is None or type(enabled) is not bool:
            raise ValueError('missing-entry')
        if enabled and not entry.pinned and sum(e.pinned for e in self.items) >= MAX_PINNED:
            raise ValueError('pin-limit')
        entry.pinned = enabled

    def remove(self, entry_id):
        entry = self.get(entry_id)
        if entry is None:
            raise ValueError('missing-entry')
        self.items.remove(entry)

    def view(self, query='', kind='all', pinned=False, literal=False, *, concealed=False):
        self.expire()
        if type(query) is not str or len(query) > 128 or kind not in ('all', 'text', 'image'):
            raise ValueError('invalid-filter')
        terms = [] if concealed or not query else [query] if literal else fold(query).split()
        rows = []
        for e in sorted(self.items, key=lambda item: not item.pinned):
            if (kind != 'all' and kind != e.kind) or (pinned and not e.pinned):
                continue
            if concealed:
                rows.append(dict(id=e.id, kind=e.kind, pinned=e.pinned))
                continue
            if terms:
                text = e.data.decode('utf-8') if e.kind == 'text' else e.summary()
                target = text if literal else fold(text)
                if not all(term in target for term in terms):
                    continue
            rows.append(dict(id=e.id, kind=e.kind, pinned=e.pinned, summary=e.summary(), size=len(e.data)))
        return rows
