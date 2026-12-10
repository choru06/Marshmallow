"""Exact Unicode search key and no-op normalization contracts."""
import random
import sys
import unicodedata
import unittest
from unittest.mock import patch

from apps.native.notes_store import search_key


def reference(value):
    if value.isascii():
        return value.casefold()
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", value).casefold())


class SearchKeyTests(unittest.TestCase):
    def test_all_codepoints_and_mixed_sequences_match(self):
        for codepoint in range(sys.maxunicode + 1):
            value = chr(codepoint)
            if search_key(value) != reference(value):
                self.fail(f"search key differs at U+{codepoint:04X}")
        rng = random.Random(309)
        pool = '각가각한글éÉe\u0301İßẞΣσςᾈ\u0345\u0300\u0315K𝔘ＡaZ\x00\ud800'
        for _ in range(20000):
            value = ''.join(rng.choices(pool, k=rng.randrange(80)))
            self.assertEqual(search_key(value), reference(value))

    def test_unchanged_casefold_avoids_redundant_nfc(self):
        with patch('apps.native.notes_store.unicodedata.normalize', wraps=unicodedata.normalize) as normalize:
            self.assertEqual(search_key('한글'), '한글')
            normalize.assert_called_once_with('NFC', '한글')
        with patch('apps.native.notes_store.unicodedata.normalize', wraps=unicodedata.normalize) as normalize:
            self.assertEqual(search_key('Straße'), 'strasse')
            self.assertEqual(normalize.call_count, 2)

    def test_subclass_keeps_original_normalization_path(self):
        class Custom(str):
            def casefold(self):
                return 'e\u0301'

            def __eq__(self, other):
                return True

        value = Custom('é')
        self.assertEqual(search_key(value), reference(value))
        self.assertEqual(search_key(value), 'é')
