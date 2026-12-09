"""RSS/Atom item selection consumes only the first MAX_ITEMS and a sentinel."""
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from apps.native import reader_core as core

URL = 'https://example.org/feed.xml'


def fixture(atom, count, duplicate=False):
    if atom:
        prefix = '<feed xmlns="http://www.w3.org/2005/Atom" xml:base="https://example.org/a/"><title>Feed</title>'
        body = ''.join(f'<entry><title>기사 {i}</title><id>{0 if duplicate else i}</id>'
                       f'<link rel="self" href="self"/><link href="{i}"/><link href="ignored"/>'
                       '<content type="text">본문</content></entry><other/>'
                       for i in range(count))
        return (prefix + body + '</feed>').encode()
    prefix = '<rss><channel><title>Feed</title>'
    body = ''.join(f'<item><title>기사 {i}</title><guid>{0 if duplicate else i}</guid>'
                   '<description>본문</description></item><other/>' for i in range(count))
    return (prefix + body + '</channel></rss>').encode()


class ObservedElement(ET.Element):
    def findall(self, *args, **kwargs):
        raise AssertionError('unbounded child list')


class FeedSelectionTests(unittest.TestCase):
    def test_no_full_lists(self):
        for atom in (False, True):
            with self.subTest(atom=atom):
                data = fixture(atom, 201)
                root = ET.fromstring(data, parser=ET.XMLParser(
                    target=ET.TreeBuilder(element_factory=ObservedElement)))
                with patch.object(core.ET, 'fromstring', return_value=root):
                    title, items, limited = core.parse_feed(data, URL)
                self.assertEqual(title, 'Feed')
                self.assertTrue(limited)
                self.assertEqual(len(items), 200)

    def test_boundaries_order_and_duplicate_budget(self):
        for atom in (False, True):
            for count in (0, 1, 199, 200, 201, 300):
                for duplicate in (False, True):
                    with self.subTest(atom=atom, count=count, duplicate=duplicate):
                        title, items, limited = core.parse_feed(fixture(atom, count, duplicate), URL)
                        size = min(count, 1 if duplicate else 200)
                        self.assertEqual(title, 'Feed')
                        self.assertEqual(limited, count > 200)
                        self.assertEqual([row['title'] for row in items], [f'기사 {i}' for i in range(size)])
                        self.assertEqual([row['body'] for row in items], ['본문'] * size)
                        if atom:
                            self.assertEqual([row['link'] for row in items],
                                             [f'https://example.org/a/{i}' for i in range(size)])

    def test_large_inputs_and_late_invalid_xml(self):
        for data in (b'<rss><channel>' + b'<item/>' * 140000 + b'</channel></rss>',
                     b'<feed xmlns="http://www.w3.org/2005/Atom">' + b'<entry/>' * 100000 + b'</feed>'):
            with self.subTest(size=len(data)):
                self.assertLess(len(data), core.MAX_FEED)
                title, items, limited = core.parse_feed(data, URL)
                self.assertTrue(limited)
                self.assertEqual(len(items), 1)
                with self.assertRaises(ET.ParseError):
                    core.parse_feed(data[:-1], URL)
