"""Apply subtitle parsing limits before allocating unbounded intermediate lists."""
import tracemalloc
import unittest
from unittest.mock import patch

from apps.native import video_core as video


def cue(body, number=1):
    return f'{number}\n00:00:01,000 --> 00:00:02,000\n{body}'


class SubtitleBudgetTests(unittest.TestCase):
    def peak_failure(self, raw, code):
        tracemalloc.start()
        try:
            with self.assertRaisesRegex(ValueError, code):
                video.Subtitles(raw)
            return tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()

    def test_excessive_cue_count_never_allocates_all_blocks(self):
        raw = b'abc\n\n' * (video.MAX_SUBTITLE_BYTES // 5)
        self.assertLess(self.peak_failure(raw, 'subtitle-limit'), 6 * 1024 * 1024)

    def test_long_multiline_body_never_allocates_all_lines(self):
        raw = cue('abc\n' * 400000 + 'end').encode()
        self.assertLess(self.peak_failure(raw, 'subtitle-format'), 6 * 1024 * 1024)

    def test_long_whitespace_separator_stays_bounded(self):
        raw = (cue('한글 😀') + '\n' + ' \n' * 500000
               + '2\n00:00:02,000 --> 00:00:03,000\nnext').encode()
        tracemalloc.start()
        try:
            subs = video.Subtitles(raw)
            self.assertLess(tracemalloc.get_traced_memory()[1], 6 * 1024 * 1024)
        finally:
            tracemalloc.stop()
        self.assertEqual(subs.at(1000), '한글 😀')
        self.assertEqual(subs.at(2000), 'next')

    def test_cue_limit_exact_and_multiline_text(self):
        first = cue('한글\n  들여쓰기\n마지막')
        second = '2\n00:00:02,000 --> 00:00:03,000\n다음'
        with patch.object(video, 'MAX_CUES', 2):
            subs = video.Subtitles((first + '\n\n' + second).encode())
            self.assertEqual(subs.at(1000), '한글\n  들여쓰기\n마지막')
            self.assertEqual(subs.at(2000), '다음')
            with self.assertRaisesRegex(ValueError, 'subtitle-limit'):
                video.Subtitles((first + '\n\n' + second + '\n\n' + first).encode())

    def test_repeated_interval_returns_same_joined_text(self):
        subs = video.Subtitles((cue('첫 자막') + '\n\n' + cue('둘째 자막', 2)).encode())
        previous = subs.at(1000)
        self.assertEqual(previous, '첫 자막\n둘째 자막')
        self.assertIs(subs.at(1500), previous)
        self.assertEqual(subs.at(2000), '')
        self.assertEqual(subs.at(999), '')
        self.assertEqual(subs.at(1000), previous)
