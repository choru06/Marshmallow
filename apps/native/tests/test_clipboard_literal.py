"""Exact search must not decode full UTF-8 payloads or retain derived data."""
import random
import unittest

from apps.native.clipboard_history import History, fold


class ObservedBytes(bytes):
    def decode(self, *args, **kwargs):
        raise AssertionError('full payload decode')

    def isascii(self):
        raise AssertionError('full payload ASCII scan')


class ClipboardLiteralTests(unittest.TestCase):
    def test_literal_miss_does_not_scan_ascii_or_decode(self):
        history = History(lambda: 0)
        history.add('text', '한글😀 ABC'.encode())
        history.items[0].data = ObservedBytes(history.items[0].data)
        for query in ('missing', '\ud800', '없는 글'):
            with self.subTest(query=query):
                self.assertEqual(history.view(query, literal=True), [])
        self.assertEqual(history.view('😀', literal=True)[0]['summary'], '한글😀 ABC')

    def test_literal_and_folded_filters_against_text_reference(self):
        rng = random.Random(49)
        history = History(lambda: 0)
        alphabet = 'aA한글😀éKße\u0301\t\n\x00\U0010ffff'
        for i in range(36):
            raw = (str(i) + ''.join(rng.choices(alphabet, k=300))).encode()
            entry_id = history.add('text', raw)
            if i % 5 == 0:
                history.pin(entry_id, True)
        history.add('image', b'\x89PNG\r\n\x1a\nfixture')
        queries = ['', 'a', 'A', '한글', '😀', 'é', 'e\u0301', 'K', 'ß', 'PNG 이미지',
                   '\ud800', '\udfff', '\x00', '\U0010ffff', '\t\n', ' ']
        queries += [''.join(rng.choices(alphabet, k=rng.randrange(1, 8))) for _ in range(200)]
        for query in queries:
            for kind in ('all', 'text', 'image'):
                for pinned in (False, True):
                    for literal in (False, True):
                        for concealed in (False, True):
                            expected = []
                            terms = [] if not query or concealed else [query] if literal else fold(query).split()
                            for entry in sorted(history.items, key=lambda e: not e.pinned):
                                if kind not in ('all', entry.kind) or pinned and not entry.pinned:
                                    continue
                                row = dict(id=entry.id, kind=entry.kind, pinned=entry.pinned)
                                if not concealed:
                                    text = entry.data.decode('utf-8') if entry.kind == 'text' else entry.summary()
                                    if not all(term in (text if literal else fold(text)) for term in terms):
                                        continue
                                    row.update(summary=entry.summary(), size=len(entry.data))
                                expected.append(row)
                            self.assertEqual(history.view(query, kind, pinned, literal, concealed=concealed), expected)
        self.assertEqual(set(vars(history)), {'clock', 'deadline', 'items', 'generation', 'expirations'})
        history.clear()
        self.assertEqual(history.view('한글', literal=True), [])
