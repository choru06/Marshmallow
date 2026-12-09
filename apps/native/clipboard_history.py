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
_ASCII_SUMMARY = bytes(i if 32 <= i <= 126 else 32 for i in range(256))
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
            prefix = self.data[:120]
            if prefix.isascii():
                return prefix.translate(_ASCII_SUMMARY).decode('ascii')
            text = self.data[:480].decode('utf-8', errors='ignore')
            return ''.join(c if c.isprintable() else ' ' for c in text[:120])
        return 'PNG 이미지'


class History:
    def __init__(self, clock):
        self.clock = clock
        self.deadline = None
        self.items = []
        # Each clear retires the session; expirations lets the owner report
        # an expiry exactly once, whichever call happened to perform it.
        self.generation = 0
        self.expirations = 0

    def begin(self):
        self.expire()
        if self.deadline is None:
            self.deadline = self.clock() + SESSION_SECONDS

    def expire(self, now=None):
        if self.deadline is not None and (self.clock() if now is None else now) >= self.deadline:
            self.clear()
            self.expirations += 1
            return True
        return False

    def clear(self):
        self.generation += 1
        self.items.clear()
        self.deadline = None

    def clear_unpinned(self):
        """Keep pinned entries within their original session, never extend it."""
        self.expire()
        keep = [entry for entry in self.items if entry.pinned]
        removed = len(self.items) - len(keep)
        if not keep or not removed:
            return 0
        # Invalidate a capture or view that started before the cleanup.
        self.generation += 1
        self.items = keep
        return removed

    def _require_session(self, generation):
        now = self.clock()
        self.expire(now)
        if generation != self.generation:
            raise ValueError('session-expired')
        return now

    def add(self, kind, data, *, expected_generation=None):
        self.expire()
        generation = self.generation if expected_generation is None else expected_generation
        if generation != self.generation:
            raise ValueError('session-expired')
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
            self._require_session(generation)
            self.items.remove(old)
            self.items.insert(0, old)
            return old.id
        keep = list(self.items)
        size = sum(len(e.data) for e in keep) + len(data)
        while len(keep) >= MAX_ITEMS or size > MAX_BYTES:
            index = next((i for i in range(len(keep)-1, -1, -1) if not keep[i].pinned), None)
            if index is None:
                self._require_session(generation)
                raise ValueError('history-full')
            size -= len(keep.pop(index).data)
        entry = Entry(uuid.uuid4().hex, kind, data, digest)
        # Commit only to the session that supplied the copied list.
        now = self._require_session(generation)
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
        generation = self.generation
        terms = [] if concealed or not query else [query] if literal else fold(query).split()
        # Captured text is valid UTF-8. Exact substring matching in UTF-8
        # preserves code-point boundaries; surrogatepass produces byte
        # sequences that cannot appear in valid captured text.
        literal_bytes = query.encode('utf-8', errors='surrogatepass') if terms and literal else None
        ascii_terms = ([term.encode('ascii') for term in terms]
                       if terms and not literal and all(term.isascii() for term in terms) else None)
        rows = []
        for e in sorted(self.items, key=lambda item: not item.pinned):
            if (kind != 'all' and kind != e.kind) or (pinned and not e.pinned):
                continue
            if concealed:
                rows.append(dict(id=e.id, kind=e.kind, pinned=e.pinned))
                continue
            if terms:
                # ASCII casefold equals bytes.lower. No decoded or folded
                # clipboard payload is retained beyond this view.
                if e.kind == 'text' and literal_bytes is not None:
                    if literal_bytes not in e.data:
                        continue
                elif e.kind == 'text' and e.data.isascii():
                    if ascii_terms is None:
                        continue
                    target = e.data.lower()
                    if not all(term in target for term in ascii_terms):
                        continue
                else:
                    text = e.data.decode('utf-8') if e.kind == 'text' else e.summary()
                    target = text if literal else fold(text)
                    if not all(term in target for term in terms):
                        continue
            rows.append(dict(id=e.id, kind=e.kind, pinned=e.pinned, summary=e.summary(), size=len(e.data)))
        return [] if self.expire() or generation != self.generation else rows
