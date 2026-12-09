"""Explicit reselection renews only the selected queue entries."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.native import video_core as video


class VideoReselectTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.a = self.root / '렌더.mp4'
        self.b = self.root / 'second.mkv'
        self.a.write_bytes(b'old')
        self.b.write_bytes(b'second')
        self.queue = video.VideoQueue()
        self.queue.add([self.a, self.b])

    def test_reselect_replaced_file_without_changing_order(self):
        replacement = self.root / 'new.mp4'
        replacement.write_bytes(b'new render')
        replacement.replace(self.a)
        with self.assertRaisesRegex(ValueError, 'changed-file'):
            self.queue.source(0)
        self.queue.add([self.a, self.a])
        self.assertEqual(self.queue.source(0), str(self.a))
        self.assertEqual(self.queue.source(1), str(self.b))
        self.assertEqual([row['path'] for row in self.queue.rows()], [str(self.a), str(self.b)])

    def test_reselection_at_capacity_and_unselected_file_stays_stale(self):
        self.a.write_bytes(b'changed a')
        self.b.write_bytes(b'changed b')
        with patch.object(video, 'MAX_QUEUE', 2):
            self.queue.add([self.b])
        self.assertEqual(self.queue.source(1), str(self.b))
        with self.assertRaisesRegex(ValueError, 'changed-file'):
            self.queue.source(0)

    def test_failed_batch_keeps_previous_approvals(self):
        self.a.write_bytes(b'changed a')
        old = list(self.queue.entries)
        invalid = self.root / 'link.mp4'
        invalid.symlink_to(self.b)
        with self.assertRaises(ValueError):
            self.queue.add([self.a, invalid])
        self.assertEqual(self.queue.entries, old)
        extra = self.root / 'extra.mp4'
        extra.write_bytes(b'other')
        with patch.object(video, 'MAX_QUEUE', 2):
            with self.assertRaisesRegex(ValueError, 'queue-limit'):
                self.queue.add([self.a, extra])
        self.assertEqual(self.queue.entries, old)

    def test_conflicting_repeat_in_one_selection_is_rejected(self):
        old = list(self.queue.entries)
        original = video.regular
        calls = 0
        def observe(path, suffixes):
            nonlocal calls
            calls += 1
            if calls == 2:
                self.a.write_bytes(b'changed during selection')
            return original(path, suffixes)
        with patch.object(video, 'regular', side_effect=observe):
            with self.assertRaisesRegex(ValueError, 'changed-file'):
                self.queue.add([self.a, self.a])
        self.assertEqual(self.queue.entries, old)

    def test_subtitle_fdopen_failure_closes_pinned_and_read_descriptors(self):
        path = self.root / 'test.srt'
        path.write_bytes(b'1\n00:00:00,000 --> 00:00:01,000\ntext')
        original = os.open
        descriptors = []
        def opened(*args, **kwargs):
            fd = original(*args, **kwargs)
            descriptors.append(fd)
            return fd
        try:
            with patch.object(video.os, 'open', side_effect=opened), \
                 patch.object(video.os, 'fdopen', side_effect=RuntimeError('stream failed')):
                with self.assertRaisesRegex(RuntimeError, 'stream failed'):
                    video.load_subtitles(path)
            self.assertEqual(len(descriptors), 2)
            for fd in descriptors:
                with self.assertRaises(OSError):
                    os.fstat(fd)
        finally:
            for fd in descriptors:
                try:
                    os.close(fd)
                except OSError:
                    pass
