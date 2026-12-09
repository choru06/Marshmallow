"""A failed stream wrapper must not leak the pinned music read descriptor."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import wave

from apps.native.music_core import inspect_batch, inspect_track


class MusicFdOwnershipTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / 'sample.wav'
        with wave.open(str(self.path), 'wb') as audio:
            audio.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
            audio.writeframes(b'\0\0' * 8000)

    def exercise(self, action):
        opened = []
        original = os.open
        def record(*args, **kwargs):
            fd = original(*args, **kwargs)
            opened.append(fd)
            return fd
        try:
            with patch('apps.native.music_core.os.open', side_effect=record):
                action()
            self.assertTrue(opened)
            for fd in set(opened):
                with self.assertRaises(OSError):
                    os.fstat(fd)
        finally:
            # Clean up on the intentionally failing baseline as well.
            for fd in set(opened):
                try:
                    os.close(fd)
                except OSError:
                    pass

    def test_wrapper_construction_failure_releases_both_descriptors(self):
        def action():
            with patch('apps.native.music_core.os.fdopen', side_effect=OSError('wrapper failed')):
                with self.assertRaisesRegex(OSError, 'wrapper failed'):
                    inspect_track(self.path)
        self.exercise(action)

    def test_batch_failure_does_not_accumulate_read_descriptors(self):
        def action():
            with patch('apps.native.music_core.os.fdopen', side_effect=OSError('wrapper failed')):
                for _ in range(32):
                    self.assertEqual(inspect_batch([self.path]), ([], 1))
        self.exercise(action)

    def test_parser_failure_and_normal_wave_read_release_descriptors(self):
        def fail():
            with patch('apps.native.music_core.mutagen.File', side_effect=ValueError('parser failed')):
                with self.assertRaisesRegex(ValueError, 'parser failed'):
                    inspect_track(self.path)
        self.exercise(fail)
        def valid():
            row = inspect_track(self.path)
            self.assertEqual(row['title'], 'sample')
            self.assertEqual(row['duration'], 1000)
            self.assertEqual(row['path'], str(self.path))
        self.exercise(valid)
