"""Natural file-name sort key regression."""
import random
import re
import unicodedata
import unittest

from apps.native.files import _name_key


def reference(value):
    parts = re.split(r'([0-9]+)', unicodedata.normalize('NFC', value).casefold())
    padding = []
    for index in range(1, len(parts), 2):
        digits = parts[index]
        significant = digits.lstrip('0') or '0'
        parts[index] = (len(significant), significant)
        padding.append(len(digits))
    return tuple(parts), tuple(padding), value


class FileNameKeyTests(unittest.TestCase):
    def test_key_parity_and_order(self):
        rng = random.Random(78)
        names = ['', '0000', '9' * 10000, '٠١٢', 'full０１', 'abc0001def01',
                 'Cafe\u0301', 'Café', 'asset1', 'asset001', 'asset10']
        names.extend(''.join(rng.choices('abcXYZ0123456789가가힣éßİ.０１٢\u0301',
                                        k=rng.randrange(160))) for _ in range(3000))
        self.assertEqual([_name_key(name) for name in names], [reference(name) for name in names])
        self.assertEqual(sorted(names, key=_name_key), sorted(names, key=reference))
