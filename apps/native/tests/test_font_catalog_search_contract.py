"""Font search follows literal and Korean initial matching across query changes."""
import random
import unittest
from unittest.mock import patch
from apps.native import font_catalog as fonts


class FontSearchContractTests(unittest.TestCase):
    NAMES = ['나눔스퀘어', '나눔 스퀘어', '나눔명조', 'Noto Sans 한글',
             'Noto Serif 한글', 'Noto Sans', 'Sans Noto', 'Café', 'Straße', 'ㄴㄴ', 'ᄂᄂ']

    def test_initials_and_literal_phrases(self):
        index = fonts.FontSearchIndex(self.NAMES)
        for query, expected in (
            ('ㄴㄴㅅㅋㅇ', ['나눔스퀘어']),
            ('ᄂᄂᄆᄌ', ['나눔명조']),
            ('ㄴㄴ ㅅㅋㅇ', ['나눔스퀘어', '나눔 스퀘어']),
            ('noto ㅎㄱ', ['Noto Sans 한글', 'Noto Serif 한글']),
            ('"noto sans"', ['Noto Sans 한글', 'Noto Sans']),
            ('"ㄴㄴ"', ['ㄴㄴ']),
            ('"ᄂᄂ"', ['ᄂᄂ']),
            ('cafe\u0301', ['Café']), ('STRASSE', ['Straße']),
        ):
            with self.subTest(query=query):
                self.assertEqual([r['family'] for r in index.filter(set(), query, False)], expected)
                self.assertEqual([r['family'] for r in fonts.filtered(self.NAMES, set(), query, False)], expected)

    def test_narrowing_and_widening_do_not_reuse_incompatible_match_modes(self):
        index = fonts.FontSearchIndex(self.NAMES)
        queries = ['"ㄴㄴ"', 'ㄴㄴ', 'ㄴㄴㅅ', 'ㄴㄴㅅㅋㅇ', 'ㄴㄴ', 'ᄂᄂ', '"ᄂᄂ"',
                   'noto sans', '"noto sans"', 'sans noto', 'noto', 'noto ㅎㄱ', 'ㅎㄱ', '"ㅎㄱ"',
                   'noto sans', '', '  ', 'cafe\u0301', 'STRASSE', 'missing']
        rng = random.Random(27)
        for query in queries + rng.choices(queries, k=400):
            favorites = set(rng.sample(self.NAMES, 4))
            for only in (False, True):
                self.assertEqual(index.filter(favorites, query, only),
                                 fonts.filtered(self.NAMES, favorites, query, only), (query, only))
        # A quoted literal hit cannot narrow the unquoted initial query.
        index.filter(set(), '"ㄴㄴ"', False)
        self.assertIn('나눔명조', [r['family'] for r in index.filter(set(), 'ㄴㄴ', False)])

    def test_projection_is_lazy_cached_and_restricted_to_candidates(self):
        names = ['Noto Sans 한글', 'Noto Serif 한글'] + [f'나눔 {i}' for i in range(4094)]
        index = fonts.FontSearchIndex(names)
        self.assertTrue(hasattr(fonts, 'initial_key'), 'lazy initial projection is missing')
        with patch.object(fonts, 'initial_key', wraps=fonts.initial_key) as projection:
            index.filter(set(), 'noto', False)
            self.assertEqual(projection.call_count, 0)
            index.filter(set(), 'noto ㅎ', False)
            self.assertEqual(projection.call_count, 2)
            index.filter(set(), 'noto ㅎㄱ', False)
            self.assertEqual(projection.call_count, 2)
            index.filter(set(), 'noto ㅎㄱ', False)
            self.assertEqual(projection.call_count, 2)
            index.filter({names[0]}, 'noto ㅎㄱ', True)
            self.assertEqual(projection.call_count, 2)

    def test_favorites_keep_catalog_order_and_do_not_build_full_index(self):
        names = ['Noto Sans 한글', 'Noto Serif 한글'] + [f'나눔 {i}' for i in range(4094)]
        index = fonts.FontSearchIndex(names)
        favorites = {names[-1], names[0], 'not installed'}
        with patch.object(fonts, 'key', wraps=fonts.key) as normalize:
            self.assertEqual([r['family'] for r in index.filter(favorites, '', True)], [names[0], names[-1]])
            self.assertIsNone(index._normalized)
            self.assertEqual(normalize.call_count, 0)
            self.assertEqual([r['family'] for r in index.filter(favorites, 'ㅎㄱ', True)], [names[0]])
            self.assertIsNone(index._normalized)
            self.assertLessEqual(normalize.call_count, 3)
            normalize.reset_mock()
            self.assertEqual([r['family'] for r in index.filter(favorites, 'ㅎㄱ', True)], [names[0]])
            self.assertLessEqual(normalize.call_count, 1)
