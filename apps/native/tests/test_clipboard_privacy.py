import unittest
from unittest.mock import patch
from apps.native.clipboard_history import History, Entry


class ClipboardPrivacyTests(unittest.TestCase):
    def test_concealed_rows_do_not_evaluate_content(self):
        history = History(lambda: 0)
        first = history.add('text', '비공개 내용'.encode())
        image = history.add('image', b'\x89PNG\r\n\x1a\nfixture')
        history.pin(first, True)
        with patch.object(Entry, 'summary', side_effect=AssertionError('summary read')), \
                patch('apps.native.clipboard_history.fold', side_effect=AssertionError('search normalized')):
            rows = history.view('secret', concealed=True)
            self.assertEqual(rows, [dict(id=first, kind='text', pinned=True),
                                    dict(id=image, kind='image', pinned=False)])
            self.assertEqual(history.view(kind='text', pinned=True, concealed=True), rows[:1])
        self.assertEqual(history.view()[0]['summary'], '비공개 내용')
        self.assertEqual(history.get(first).data.decode(), '비공개 내용')

    def test_empty_search_only_reads_bounded_summary(self):
        history = History(lambda: 0)
        data = ('😀한글\nA' * 2000).encode()
        entry = history.add('text', data)
        expected = ''.join(c if c.isprintable() else ' ' for c in data.decode()[:120])
        for query, literal in (('', True), ('', False), ('   ', False)):
            with self.subTest(query=query, literal=literal):
                self.assertEqual(history.view(query, literal=literal)[0]['summary'], expected)
        with patch('apps.native.clipboard_history.fold', side_effect=AssertionError('content normalized')):
            self.assertEqual(history.view()[0]['summary'], expected)
        self.assertEqual(history.view('한글')[0]['id'], entry)
        self.assertEqual(history.view('not found'), [])

    def test_multibyte_preview_matches_original_character_limit(self):
        for text in ('😀' * 140, 'a' + '😀' * 140, '한' * 250, '\n\t' * 60 + 'X'):
            entry = Entry('a', 'text', text.encode(), b'')
            self.assertEqual(entry.summary(), ''.join(c if c.isprintable() else ' ' for c in text[:120]))

    def test_conceal_preserves_expiry(self):
        now = [0]
        history = History(lambda: now[0])
        history.add('text', b'keep')
        now[0] = 900
        self.assertEqual(history.view(concealed=True), [])
        self.assertIsNone(history.deadline)
