import unittest
from unittest.mock import patch
from apps.native.clipboard_history import History, sensitive


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.history = History(lambda: self.now)

    def test_duplicate_pin_and_search(self):
        a = self.history.add('text', '한글 ABC'.encode())
        self.history.pin(a, True)
        self.history.add('text', b'Other')
        self.assertEqual(self.history.add('text', '한글 ABC'.encode()), a)
        self.assertEqual(len(self.history.items), 2)
        self.assertEqual(self.history.view('한글 abc', pinned=True)[0]['id'], a)
        self.assertEqual(self.history.view('abc', literal=True), [])
        self.assertEqual(self.history.view('ABC', literal=True)[0]['id'], a)

    def test_eviction_protects_pins_and_limit(self):
        with patch('apps.native.clipboard_history.MAX_ITEMS', 2), patch('apps.native.clipboard_history.MAX_PINNED', 1):
            a = self.history.add('text', b'first')
            self.history.pin(a, True)
            b = self.history.add('text', b'second')
            with self.assertRaises(ValueError):
                self.history.pin(b, True)
            self.history.add('text', b'third')
            self.assertIsNotNone(self.history.get(a))
            self.assertIsNone(self.history.get(b))

    def test_bytes_limit_atomic_failure(self):
        a = self.history.add('text', b'1234')
        self.history.pin(a, True)
        with patch('apps.native.clipboard_history.MAX_BYTES', 5):
            with self.assertRaisesRegex(ValueError, 'history-full'):
                self.history.add('text', b'67')
        self.assertEqual(len(self.history.items), 1)
        self.assertEqual(self.history.get(a).data, b'1234')

    def test_image_text_filter_and_validation(self):
        image = self.history.add('image', b'\x89PNG\r\n\x1a\nfixture')
        text = self.history.add('text', b'<b>plain</b>')
        self.assertEqual(self.history.view(kind='image')[0]['id'], image)
        self.assertEqual(self.history.get(text).data, b'<b>plain</b>')
        for kind, data in [('image', b'bad'), ('text', b' '), ('text', b'x'*32769)]:
            with self.assertRaises(ValueError):
                self.history.add(kind, data)

    def test_expiry_clears_pins_and_new_session(self):
        a = self.history.add('text', b'old')
        self.history.pin(a, True)
        self.now = 899
        self.history.add('text', b'new')
        self.assertEqual(self.history.deadline, 900)
        self.now = 900
        self.assertEqual(self.history.view(), [])
        self.assertIsNone(self.history.deadline)
        self.history.add('text', b'fresh')
        self.assertEqual(self.history.deadline, 1800)
        self.history.clear()
        self.assertFalse(self.history.items)

    def test_sensitive_markers(self):
        self.assertTrue(sensitive(['text/plain', 'application/x-kde-passwordManagerHint']))
        self.assertTrue(sensitive(['org.nspasteboard.ConcealedType']))
        self.assertFalse(sensitive(['text/plain']))


class TextTransformTests(unittest.TestCase):
    def test_transforms_do_not_modify_history(self):
        from apps.native.clipboard_history import transform_text, History
        history = History(lambda: 0)
        source = '  한글  \nA\nA\nB  '.encode()
        entry = history.add('text', source)
        self.assertEqual(transform_text(source, 'trim'), '한글  \nA\nA\nB')
        self.assertEqual(transform_text(source, 'single-line'), '한글 A A B')
        self.assertEqual(transform_text(source, 'unique-lines'), '  한글  \nA\nB  ')
        self.assertEqual(history.get(entry).data, source)
        with self.assertRaises(ValueError):
            transform_text(source, 'unsupported')


class ASCIIFastPathTests(unittest.TestCase):
    def test_summary_and_search_preserve_unicode_and_ascii_controls(self):
        from apps.native.clipboard_history import Entry
        for pos in range(200):
            raw = bytes(range(128)) * 3
            raw = raw[:pos] + 'é'.encode() + raw[pos:]
            expected = ''.join(c if c.isprintable() else ' '
                               for c in raw[:480].decode('utf-8', errors='ignore')[:120])
            self.assertEqual(Entry('id', 'text', raw, b'').summary(), expected)
        history = History(lambda: 0)
        a = history.add('text', b'Alpha K SS\t\x7f')
        b = history.add('text', '한글 Cafe\u0301 K ß'.encode())
        self.assertEqual([row['id'] for row in history.view('K')], [b, a])
        self.assertEqual([row['id'] for row in history.view('ß')], [b, a])
        self.assertEqual([row['id'] for row in history.view('CAFÉ')], [b])
        self.assertEqual(history.view('alpha', literal=True), [])
        self.assertEqual(history.view('Alpha', literal=True)[0]['id'], a)
        self.assertEqual(history.view('\ud800'), [])
        self.assertEqual(history.view('Alpha')[0]['summary'], 'Alpha K SS  ')

    def test_ascii_search_skips_payload_fold_and_concealment_reads_no_summary(self):
        from apps.native import clipboard_history as core
        history = History(lambda: 0)
        a = history.add('text', b'Alpha ' * 5000)
        with patch.object(core, 'fold', wraps=core.fold) as fold:
            self.assertEqual(history.view('alpha')[0]['id'], a)
            self.assertEqual(fold.call_count, 1)
        with patch.object(core.Entry, 'summary', side_effect=AssertionError('hidden summary')), \
                patch.object(core, 'fold', side_effect=AssertionError('hidden fold')):
            self.assertEqual(history.view('alpha', concealed=True),
                             [dict(id=a, kind='text', pinned=False)])
        self.assertEqual(set(vars(history)), {'clock', 'deadline', 'items', 'generation', 'expirations'})
        history.clear()
        self.assertEqual(history.view('alpha'), [])
