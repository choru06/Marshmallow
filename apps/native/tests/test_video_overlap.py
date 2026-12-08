import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
from apps.native.video_core import Subtitles, VideoQueue, load_subtitles


def srt(cues):
    def clock(ms):
        seconds, ms = divmod(ms, 1000)
        return f'00:00:{seconds:02},{ms:03}'
    return '\n\n'.join(f'{i+1}\n{clock(start)} --> {clock(end)}\n{body}'
                       for i, (start, end, body) in enumerate(cues)).encode('utf-8')


class OverlapTests(unittest.TestCase):
    def test_overlap_order_boundaries_and_gap(self):
        subs = Subtitles(srt([(1000, 4000, '한글'), (2000, 3000, '<b>평문</b>'),
                              (2000, 5000, '동시'), (5000, 6000, '다음'), (7000, 8000, '끝')]))
        for pos, expected in [(999, ''), (1000, '한글'), (2000, '한글\n<b>평문</b>\n동시'),
                              (3000, '한글\n동시'), (4000, '동시'), (5000, '다음'),
                              (6000, ''), (7000, '끝'), (8000, '')]:
            self.assertEqual(subs.at(pos), expected)

    def test_overlap_cap_and_touching_intervals(self):
        cues = [(0, 2000, str(i)) for i in range(4)]
        self.assertEqual(Subtitles(srt(cues + [(2000, 3000, 'next')])).at(2000), 'next')
        with self.assertRaisesRegex(ValueError, 'subtitle-overlap-limit'):
            Subtitles(srt(cues + [(1000, 2000, 'overflow')]))

    def test_index_matches_linear_reference(self):
        cues = [(i*100, i*100+350, str(i)) for i in range(120)]
        subs = Subtitles(srt(cues[::-1]))
        for pos in range(0, 12500, 17):
            self.assertEqual(subs.at(pos), '\n'.join(body for start, end, body in cues if start <= pos < end))

    def test_reject_replaced_subtitle_after_pinning(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'text.srt'
            path.write_bytes(srt([(0, 1000, 'old')]))
            real = os.open
            def replace(name, flags, *args, **kwargs):
                fd = real(name, flags, *args, **kwargs)
                if name == path and flags & os.O_PATH:
                    path.rename(path.with_suffix('.saved'))
                    path.write_bytes(srt([(0, 1000, 'new')]))
                return fd
            with patch('apps.native.video_core.os.open', side_effect=replace):
                with self.assertRaisesRegex(ValueError, 'changed-file'):
                    load_subtitles(path)

    def test_video_same_size_edit_with_restored_mtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'render.mp4'
            path.write_bytes(b'old')
            queue = VideoQueue()
            queue.add([path])
            before = path.stat()
            time.sleep(.02)
            path.write_bytes(b'new')
            os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
            self.assertNotEqual(path.stat().st_ctime_ns, before.st_ctime_ns)
            with self.assertRaisesRegex(ValueError, 'changed-file'):
                queue.source(0)

    def test_fifo_rejected_without_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'fifo.srt'
            os.mkfifo(path)
            with self.assertRaises(ValueError):
                load_subtitles(path)
