import unittest
from unittest.mock import patch

from apps.native.reader_core import MAX_BODY, Plain, parse_feed, plain

URL = 'https://example.org/feed'


def rss(body):
    return (b'<rss><channel><title>Example</title><item><guid>1</guid>'
            b'<description><![CDATA[' + body + b']]></description></item></channel></rss>')


def atom(body):
    return (b'<feed xmlns="http://www.w3.org/2005/Atom"><title>Example</title>'
            b'<entry><id>1</id><summary type="html"><![CDATA[' + body +
            b']]></summary></entry></feed>')


class ReaderHTMLBoundsTests(unittest.TestCase):
    def test_large_incomplete_markup_is_rejected_before_close(self):
        for wrap in (rss, atom):
            for fragment in (b'</', b'<!--', b'<?', b'<a '):
                with self.subTest(wrap=wrap.__name__, fragment=fragment):
                    # A deterministic guard: never let the costly recovery
                    # loop run, even on a fast CI runner.
                    with patch.object(Plain, 'close', side_effect=AssertionError('unbounded recovery')):
                        with self.assertRaisesRegex(ValueError, 'html-incomplete-limit'):
                            parse_feed(wrap(fragment * 2000), URL)

    def test_long_complete_markup_is_not_limited(self):
        body = b'<p>' + b'x' * (MAX_BODY * 4) + b'</p>'
        body += b'<script>' + b'<' * 3000 + b'</script>'
        for wrap in (rss, atom):
            with self.subTest(wrap=wrap.__name__):
                self.assertEqual(parse_feed(wrap(body), URL)[1][0]['body'], 'x' * MAX_BODY)

    def test_long_entity_tail_without_markup_is_preserved(self):
        body = b'<p>start</p>' + b'&' * (MAX_BODY * 2)
        expected = 'start\n' + '&' * (MAX_BODY - 6)
        for wrap in (rss, atom):
            with self.subTest(wrap=wrap.__name__):
                self.assertEqual(parse_feed(wrap(body), URL)[1][0]['body'], expected)

    def test_short_incomplete_markup_keeps_existing_recovery(self):
        self.assertEqual(plain('<b>hello</b> </', MAX_BODY), 'hello </')
        self.assertEqual(plain('a &amp; b', MAX_BODY), 'a & b')
        self.assertEqual(plain('<script>hidden</script><p>visible</p>', MAX_BODY), 'visible')
