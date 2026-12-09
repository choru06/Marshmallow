"""Long feed text retains exact Unicode normalization and bounded fast-path work."""
import random
import tracemalloc
import unittest
import xml.etree.ElementTree as ET

from apps.native import reader_core as core


def reference(value, limit):
    return '\n'.join(' '.join(line.split()) for line in value.splitlines() if line.strip())[:limit]


class ReaderTextPrefixTests(unittest.TestCase):
    def test_prefix_bounded_peak(self):
        value = '한글  ABC\r\n' * 70000
        node = ET.Element('entry')
        ET.SubElement(node, 'body').text = value
        for method in (lambda: core.plain(value, 8192),
                       lambda: core.atom_text(node, 'body', 8192)):
            expected = reference(value, 8192)
            tracemalloc.start()
            try:
                result = method()
                peak = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
            with self.subTest(method=method):
                self.assertEqual(result, expected)
                self.assertLess(peak, 512 * 1024)

    def test_equivalence(self):
        rng = random.Random(1603)
        alphabet = 'a한😀ABC\n\r\t\v\f\x1c\x1d\x1e\x85\u2028\u2029\u00a0\u3000 '
        values = ['x' * 100000, ' ' * 50000 + 'tail', '\n' * 50000,
                  'a\n' * 30000, 'a' * 4095 + '\r\n' + 'b' * 8000,
                  'x' * 4095 + ' ' + 'b' * 8000, 'x' * 4095 + '\n' + 'b' * 8000]
        values += [''.join(rng.choices(alphabet, k=rng.randrange(3500, 16000))) for _ in range(100)]
        for value in values:
            node = ET.Element('entry')
            ET.SubElement(node, 'body').text = value
            for limit in (0, 1, 9, 128, 8192, 10000, -1):
                expected = reference(value, limit)
                self.assertEqual(core.plain(value, limit), expected)
                self.assertEqual(core.atom_text(node, 'body', limit), expected)

    def test_markup_and_literal_atom_text(self):
        visible = '한글   😀\n' * 10000
        node = ET.Element('entry')
        body = ET.SubElement(node, 'body', type='xhtml')
        wrapper = ET.SubElement(body, '{http://www.w3.org/1999/xhtml}div')
        script = ET.SubElement(wrapper, '{http://www.w3.org/1999/xhtml}script')
        script.text = 'hidden' * 2000
        script.tail = visible
        self.assertEqual(core.atom_text(node, 'body', 8192), reference(visible, 8192))
        self.assertEqual(core.plain('<script>hidden</script>' + visible, 8192), reference(visible, 8192))
        body.set('type', 'text')
        body.remove(wrapper)
        body.text = '<b>literal</b> ' + visible
        self.assertEqual(core.atom_text(node, 'body', 8192), reference(body.text, 8192))
