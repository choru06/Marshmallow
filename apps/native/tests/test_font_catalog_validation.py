"""Font catalog whole-string validation preserves the original Unicode policy."""
import random
import sys
import unittest
from apps.native.font_catalog import valid_name, catalog, key, MAX_FAMILIES


def reference(value):
    return type(value) is str and 0 < len(value) <= 256 and all(c.isprintable() for c in value)


class FontValidationTests(unittest.TestCase):
    def test_unicode_and_length_contract(self):
        for cp in range(sys.maxunicode + 1):
            value = chr(cp)
            if valid_name(value) != reference(value):
                self.fail(f'printability mismatch: U+{cp:04X}')
        class StringSubclass(str):
            pass
        for value in (None, 3, b'x', [], {}, '', ' '*256, 'a'*257, StringSubclass('font')):
            self.assertEqual(valid_name(value), reference(value))
        rng = random.Random(739)
        pool = 'CaféStraße\n\r\t\0\x7f\u200b\u202e\u202f\u00a0\ud800😀한글가 中文 हिन्दी ελληνικά'
        for _ in range(20000):
            value = ''.join(rng.choices(pool, k=rng.randrange(300)))
            self.assertEqual(valid_name(value), reference(value))

    def test_catalog_order_deduplication_and_limit_unchanged(self):
        names = ['Café', 'Cafe\u0301', '한글', '한글', '', None, '\u202e', 'a'*257]
        names += [f'Family {i:05d}' for i in range(MAX_FAMILIES+10)]
        names += names[:100]
        expected = sorted({v for v in names if reference(v)}, key=lambda v:(key(v),v))
        self.assertEqual(catalog(iter(names)), (expected[:MAX_FAMILIES], len(expected)>MAX_FAMILIES))


if __name__ == '__main__':
    unittest.main()
