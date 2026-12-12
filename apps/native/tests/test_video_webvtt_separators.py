"""Consecutive whitespace separator lines are not cue or metadata blocks."""
import tracemalloc
import unittest
from unittest.mock import patch

from apps.native import video_core as video


class WebVttSeparatorTests(unittest.TestCase):
    def test_mixed_blank_lines_preserve_cues_metadata_and_indentation(self):
        for sep in ('\n\n', '\n \n\t\n\n  \n', '\n\t\n \n'):
            with self.subTest(sep=sep):
                text = sep.join(['WEBVTT', 'NOTE comment\nignored',
                                 'STYLE\n::cue { color: red }',
                                 'id\n00:01.000 --> 00:02.000\n한글\n  indent  ',
                                 '00:02.000 --> 00:03.000\nnext'])
                for ending in ('\n', '\r\n', '\r'):
                    subs = video.Subtitles(text.replace('\n', ending).encode('utf-8-sig'), webvtt=True)
                    self.assertEqual(subs.at(1000), '한글\n  indent  ')
                    self.assertEqual(subs.at(2000), 'next')
                    self.assertEqual(subs.at(3000), '')

    def test_long_separator_is_one_bounded_block(self):
        text = 'WEBVTT\n' + ' \n' * 500000 + '00:01.000 --> 00:02.000\n한글'
        raw = text.encode()
        tracemalloc.start()
        try:
            subs = video.Subtitles(raw, webvtt=True)
            self.assertLess(tracemalloc.get_traced_memory()[1], 4 * 1024 * 1024)
        finally:
            tracemalloc.stop()
        self.assertEqual(subs.at(1000), '한글')

    def test_limits_and_unsupported_timeline_still_rejected(self):
        cue = '00:01.000 --> 00:02.000\nx'
        with patch.object(video, 'MAX_CUES', 2):
            with self.assertRaisesRegex(ValueError, 'subtitle-limit'):
                video.Subtitles(('WEBVTT\n\n' + '\n\n'.join([cue] * 3)).encode(), webvtt=True)
        for text in ('WEBVTT\nX-TIMESTAMP-MAP=foo\n\n' + cue,
                     'WEBVTT\n\n00:01.000 --> 00:02.000\n<00:01.500>text'):
            with self.assertRaisesRegex(ValueError, 'subtitle-format'):
                video.Subtitles(text.encode(), webvtt=True)

    def test_trailing_blank_lines_preserve_last_caption(self):
        text = 'WEBVTT\n\n00:01.000 --> 00:02.000\n한글\n  caption  '
        for suffix in ('', '\n', '\n \n', '\n\n \n', '\n\t\n \n', '\n \t'):
            for ending in ('\n', '\r\n', '\r'):
                with self.subTest(suffix=suffix, ending=ending):
                    raw = (text + suffix).replace('\n', ending).encode('utf-8-sig')
                    subs = video.Subtitles(raw, webvtt=True)
                    self.assertEqual(subs.at(1000), '한글\n  caption  ')
                    self.assertEqual(subs.at(2000), '')

    def test_long_trailing_separator_does_not_count_as_caption_or_block(self):
        text = 'WEBVTT\n\n00:01.000 --> 00:02.000\ncaption  \n' + ' \n' * 500000
        raw = text.encode()
        tracemalloc.start()
        try:
            subs = video.Subtitles(raw, webvtt=True)
            self.assertLess(tracemalloc.get_traced_memory()[1], 4 * 1024 * 1024)
        finally:
            tracemalloc.stop()
        self.assertEqual(subs.at(1000), 'caption  ')

    def test_trailing_separator_does_not_hide_missing_caption_or_invalid_block(self):
        for text in ('WEBVTT', 'WEBVTT\n\n00:01.000 --> 00:02.000',
                     'WEBVTT\n\n00:01.000 --> 00:02.000\nx\n\ninvalid'):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, 'subtitle-format'):
                video.Subtitles((text + '\n\t\n \n').encode(), webvtt=True)
