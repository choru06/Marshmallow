"""External WebVTT captions share the bounded playback interval index."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.native import video_core as video


def vtt(*blocks):
    return ('WEBVTT\n\n' + '\n\n'.join(blocks)).encode('utf-8')


CUE = '00:01.000 --> 00:02.000\n한글 <b>caption</b>'


def track(header):
    return (header + '\n\n' + CUE).encode('utf-8')


class WebVttTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def read(self, raw, name='captions.VTT'):
        path = self.root / name
        path.write_bytes(raw)
        return video.load_subtitles(path)

    def test_local_file_bom_crlf_identifiers_settings_and_overlap(self):
        text = ('WEBVTT captions\n\nNOTE source comment\nnot a cue\n\n'
                'STYLE\n::cue { color: red }\n\n'
                'speaker-1\n00:01.000 --> 00:03.000 align:start\n<v Ada><b>한글</b> &amp; &lt;tag&gt;\n\n'
                '00:00:02.000\t-->\t00:00:04.000\nSecond\n\n'
                '00:04.000 --> 00:05.000\nNext')
        subs = self.read(text.replace('\n', '\r\n').encode('utf-8-sig'))
        for position, expected in [(999, ''), (1000, 'Ada: 한글 & <tag>'),
                                   (2000, 'Ada: 한글 & <tag>\nSecond'), (3000, 'Second'),
                                   (4000, 'Next'), (5000, ''), (1000, 'Ada: 한글 & <tag>')]:
            self.assertEqual(subs.at(position), expected)

    def test_strict_header_and_format_specific_timestamp(self):
        for raw in (b'WEBVTTbad\n\n00:00.000 --> 00:01.000\nx',
                    b'WEBVTT\nX-TIMESTAMP-MAP=LOCAL:00:00.000,MPEGTS:90000\n\n00:00.000 --> 00:01.000\nx',
                    vtt('00:00,000 --> 00:01,000\nx'), vtt('00:02.000 --> 00:01.000\nx'),
                    vtt('00:00.000 --> 00:01.000\n<00:00.500>x')):
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, 'subtitle-format'):
                self.read(raw)
        with self.assertRaisesRegex(ValueError, 'subtitle-format'):
            self.read(vtt('00:00.000 --> 00:01.000\nx'), 'captions.srt')

    def test_plain_text_no_double_entity_decoding_or_markup_execution(self):
        subs = self.read(vtt('00:00.000 --> 00:01.000\n&lt;b&gt; &amp;lt; <script>plain</script>'))
        self.assertEqual(subs.at(0), '<b> &lt; <script>plain</script>')

    def test_budget_overlap_and_body_limits(self):
        cue = '00:00.000 --> 00:01.000\nx'
        with patch.object(video, 'MAX_CUES', 2):
            self.assertEqual(self.read(vtt(cue, 'NOTE comment', cue)).at(0), 'x\nx')
            with self.assertRaisesRegex(ValueError, 'subtitle-limit'):
                self.read(vtt(cue, cue, cue))
        with self.assertRaisesRegex(ValueError, 'subtitle-overlap-limit'):
            self.read(vtt(*([cue] * 5)))
        with self.assertRaisesRegex(ValueError, 'subtitle-format'):
            self.read(vtt('00:00.000 --> 00:01.000\n' + 'x' * 1001))

    def test_special_files_and_replacement_are_not_accepted(self):
        raw = vtt('00:00.000 --> 00:01.000\nold')
        path = self.root / 'track.vtt'
        path.write_bytes(raw)
        link = self.root / 'link.vtt'
        link.symlink_to(path)
        fifo = self.root / 'fifo.vtt'
        os.mkfifo(fifo)
        for bad in (link, fifo):
            with self.assertRaises(ValueError):
                video.load_subtitles(bad)
        original = os.open
        def replace(name, flags, *args, **kwargs):
            fd = original(name, flags, *args, **kwargs)
            if name == path and flags & os.O_PATH:
                path.rename(path.with_suffix('.old'))
                path.write_bytes(vtt('00:00.000 --> 00:01.000\nnew'))
            return fd
        with patch.object(video.os, 'open', side_effect=replace):
            with self.assertRaisesRegex(ValueError, 'changed-file'):
                video.load_subtitles(path)

    def test_local_caption_metadata_with_bom_and_line_endings(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'captions.VTT'
            for newline in ('\n', '\r\n', '\r'):
                for header in ('WEBVTT\nKind: captions\nLanguage: ko-KR',
                               'WEBVTT exported\nLanguage: en-US\nKind: subtitles',
                               'WEBVTT\nKind: captions', 'WEBVTT\nLanguage: zh-Hant-TW'):
                    with self.subTest(header=header, newline=newline):
                        path.write_bytes(track(header).decode('utf-8').replace('\n', newline).encode('utf-8-sig'))
                        subs = video.load_subtitles(path)
                        self.assertEqual([subs.at(t) for t in (999, 1000, 1999, 2000)],
                                         ['', '한글 caption', '한글 caption', ''])

    def test_rejects_timeline_and_non_caption_metadata(self):
        for line in ('X-TIMESTAMP-MAP=LOCAL:00:00.000,MPEGTS:90000',
                     'Kind: chapters', 'Kind: metadata', 'Kind: descriptions',
                     'Language: ', 'Language: <script>', 'Language: en --> x',
                     'Language: en\nLanguage: ko', 'Kind: captions\nKind: subtitles',
                     'Unknown: value', 'Language: ' + 'a' * 1000):
            with self.subTest(line=line), self.assertRaisesRegex(ValueError, 'subtitle-format'):
                video.Subtitles(track('WEBVTT\n' + line), webvtt=True)

    def test_does_not_swallow_cue_without_blank_line(self):
        with self.assertRaisesRegex(ValueError, 'subtitle-format'):
            video.Subtitles(('WEBVTT\nLanguage: ko\n' + CUE).encode(), webvtt=True)

    def test_header_without_metadata_remains_unchanged(self):
        for header in ('WEBVTT', 'WEBVTT exported captions'):
            self.assertEqual(video.Subtitles(track(header), webvtt=True).at(1000), '한글 caption')


if __name__ == '__main__':
    unittest.main()
