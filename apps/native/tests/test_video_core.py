import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from apps.native.video_core import VideoQueue, Subtitles, load_subtitles


class VideoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.queue = VideoQueue()

    def file(self, name, data=b'fixture'):
        path = self.root / name
        path.write_bytes(data)
        return path

    def test_queue_order_duplicates_and_remove(self):
        a, b = self.file('한글.MP4'), self.file('render.mkv')
        self.queue.add([a, b, a])
        self.assertEqual([r['name'] for r in self.queue.rows()], [a.name, b.name])
        self.assertEqual(self.queue.source(1), str(b))
        self.queue.remove(0)
        self.assertEqual(self.queue.source(0), str(b))
        with self.assertRaises(ValueError):
            self.queue.source(-1)

    def test_reject_special_links_and_atomic_batch(self):
        a = self.file('a.mp4')
        link = self.root / 'link.mp4'
        link.symlink_to(a)
        fifo = self.root / 'pipe.mp4'
        os.mkfifo(fifo)
        for bad in (link, fifo, self.file('a.m3u'), Path('relative.mp4')):
            with self.assertRaises(ValueError):
                self.queue.add([a, bad])
            self.assertEqual(self.queue.rows(), [])

    def test_changed_file_and_limit(self):
        a, b = self.file('a.mp4'), self.file('b.mp4')
        self.queue.add([a])
        a.write_bytes(b'changed-size')
        with self.assertRaisesRegex(ValueError, 'changed-file'):
            self.queue.source(0)
        with patch('apps.native.video_core.MAX_QUEUE', 1):
            with self.assertRaisesRegex(ValueError, 'queue-limit'):
                self.queue.add([b])
        self.assertEqual(len(self.queue.rows()), 1)

    def test_subtitle_boundaries_and_unicode(self):
        raw = '2\r\n00:00:03,000 --> 00:00:04,000\r\n둘째\r\n\r\n1\r\n00:00:01,000 --> 00:00:02,500\r\n한글 😀\r\n<b>그대로</b>\r\n'.encode('utf-8-sig')
        subs = load_subtitles(self.file('a.srt', raw))
        self.assertEqual(subs.at(999), '')
        self.assertEqual(subs.at(1000), '한글 😀\n<b>그대로</b>')
        self.assertEqual(subs.at(2500), '')
        self.assertEqual(subs.at(3000), '둘째')
        self.assertEqual(subs.at(4000), '')

    def test_subtitle_whitespace_and_line_endings(self):
        for separator in ('\n\n', '\n \n\t\n', '\n\n \n\t \n', '\n\t\n\n'):
            for arrow in (' --> ', '\t-->\t', '  -->  ', '-->', ' \t-->\t '):
                for newline in ('\n', '\r\n', '\r'):
                    with self.subTest(separator=separator, arrow=arrow, newline=newline):
                        text = ('1\n00:00:00,000' + arrow + '00:00:01,000\n한글 😀'
                                + separator + '2\n00:00:01,000' + arrow
                                + '00:00:02,000\n<b>그대로</b>')
                        subs = Subtitles(text.replace('\n', newline).encode('utf-8-sig'))
                        self.assertEqual(subs.at(0), '한글 😀')
                        self.assertEqual(subs.at(999), '한글 😀')
                        self.assertEqual(subs.at(1000), '<b>그대로</b>')
                        self.assertEqual(subs.at(2000), '')

    def test_subtitle_whitespace_does_not_relax_content_or_overlap_limits(self):
        for raw in (b'1\n00:00:01,000-->00:00:00,000\nx',
                    b'1\n00:00:60,000 --> 00:01:01,000\nx',
                    b'1\n00:00:00,000-->00:00:01,000\nx\0',
                    b'1\n00:00:00,000-->00:00:01,000\n' + b'x' * 1001):
            with self.subTest(raw=raw[:60]), self.assertRaises(ValueError):
                Subtitles(raw)
        cues = '\n \n\t\n'.join(f'{i}\n00:00:00,000-->00:00:01,000\nx'
                                 for i in range(1, 6)).encode()
        with self.assertRaisesRegex(ValueError, 'subtitle-overlap-limit'):
            Subtitles(cues)
        with patch('apps.native.video_core.MAX_CUES', 3):
            with self.assertRaisesRegex(ValueError, 'subtitle-limit'):
                Subtitles(cues)

    def test_subtitle_invalid(self):
        for raw in (b'\xff', b'1\n00:00:02,000 --> 00:00:01,000\nx', b''):
            with self.assertRaises(ValueError):
                Subtitles(raw)
        with patch('apps.native.video_core.MAX_SUBTITLE_BYTES', 2):
            with self.assertRaisesRegex(ValueError, 'subtitle-limit'):
                load_subtitles(self.file('a.srt', b'long'))

    def test_subtitle_link_rejected(self):
        a = self.file('a.srt', b'1\n00:00:00,000 --> 00:00:01,000\nx')
        link = self.root / 'link.srt'
        link.symlink_to(a)
        with self.assertRaises(ValueError):
            load_subtitles(link)

    def test_explicit_reselection_refreshes_identity_without_reordering(self):
        a, b = self.file('a.mp4'), self.file('b.mp4')
        self.assertEqual(self.queue.add([a, b]), [])
        a.write_bytes(b'new render')
        with self.assertRaisesRegex(ValueError, 'changed-file'):
            self.queue.source(0)
        self.assertEqual(self.queue.add([a, a]), [0])
        self.assertEqual(self.queue.source(0), str(a))
        self.assertEqual(self.queue.source(1), str(b))
        self.assertEqual(self.queue.add([a, b]), [])
        a.write_bytes(b'newer render')
        with self.assertRaisesRegex(ValueError, 'changed-file'):
            self.queue.source(0)

    def test_reselection_is_atomic_on_invalid_or_over_limit_batch(self):
        a, b = self.file('a.mp4'), self.file('b.mp4')
        self.queue.add([a])
        a.write_bytes(b'new render')
        before = list(self.queue.entries)
        link = self.root / 'link.mp4'
        link.symlink_to(a)
        with self.assertRaises(ValueError):
            self.queue.add([a, link])
        self.assertEqual(self.queue.entries, before)
        with patch('apps.native.video_core.MAX_QUEUE', 1):
            with self.assertRaisesRegex(ValueError, 'queue-limit'):
                self.queue.add([a, b])
        self.assertEqual(self.queue.entries, before)

    def test_reselection_rejects_file_changed_during_batch(self):
        from apps.native.video_core import regular
        a = self.file('a.mp4')
        self.queue.add([a])
        before = list(self.queue.entries)
        a.write_bytes(b'new render')
        calls = 0

        def replace(path, suffixes):
            nonlocal calls
            calls += 1
            if calls == 2:
                a.write_bytes(b'another render during selection')
            return regular(path, suffixes)

        with patch('apps.native.video_core.regular', side_effect=replace):
            with self.assertRaisesRegex(ValueError, 'changed-file'):
                self.queue.add([a])
        self.assertEqual(self.queue.entries, before)
