"""Exact embedded-art reuse without skipping per-track observations."""
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import wave

from mutagen.id3 import APIC, TIT2
from mutagen.wave import WAVE
from PIL import Image
from apps.native import music_core as core


def picture(color):
    out = BytesIO()
    Image.new('RGB', (512, 384), color).save(out, 'PNG')
    return out.getvalue()


def audio(path, art):
    with wave.open(str(path), 'wb') as stream:
        stream.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
        stream.writeframes(b'\0\0' * 8000)
    media = WAVE(path)
    media.add_tags()
    media.tags.add(TIT2(encoding=3, text=[path.stem]))
    if art is not None:
        media.tags.add(APIC(encoding=3, mime='image/png', type=3, desc='', data=art))
    media.save()
    return path


class BatchArtworkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_identical_art_distinct_tracks_and_file_checks(self):
        red, blue = picture('red'), picture('blue')
        paths = [audio(self.root / f'{i}.wav', art) for i, art in enumerate([red, red, blue, red])]
        expected = [core.inspect_track(path) for path in paths]
        with patch.object(core, 'thumbnail', wraps=core.thumbnail) as render, \
                patch.object(core.mutagen, 'File', wraps=core.mutagen.File) as parse:
            rows, skipped = core.inspect_batch(paths + [self.root / 'missing.wav', paths[0]])
            self.assertEqual(render.call_count, 2)
            self.assertEqual(parse.call_count, 4)
        self.assertEqual((rows, skipped), (expected, 1))
        self.assertEqual(len({row['identity'] for row in rows}), 4)
        # Separate batches must not retain original artwork.
        with patch.object(core, 'thumbnail', wraps=core.thumbnail) as render:
            self.assertEqual(core.inspect_batch(paths), (expected, 0))
            self.assertEqual(render.call_count, 2)

    def test_broken_art_is_never_cached(self):
        paths = [audio(self.root / f'{i}.wav', b'broken') for i in range(2)]
        with patch.object(core, 'thumbnail', wraps=core.thumbnail) as render:
            rows, skipped = core.inspect_batch(paths)
            self.assertEqual(render.call_count, 2)
        self.assertEqual(skipped, 0)
        self.assertEqual([row['art'] for row in rows], [b'', b''])

    def test_existing_file_cache_and_single_track(self):
        paths = [audio(self.root / f'{i}.wav', picture('red')) for i in range(2)]
        cache = core.InspectionCache()
        expected = core.inspect_track(paths[0], cache=cache)
        with patch.object(core, 'thumbnail', wraps=core.thumbnail) as render:
            self.assertEqual(core.inspect_batch([paths[0]], cache=cache), ([expected], 0))
            self.assertEqual(render.call_count, 0)
            rows, skipped = core.inspect_batch(paths, cache=cache)
            self.assertEqual(render.call_count, 1)
        self.assertEqual(skipped, 0)
        self.assertEqual(rows, [core.inspect_track(path) for path in paths])

    def test_index_collision_requires_complete_byte_equality(self):
        cache = core._BatchArtwork()
        a = b'a' * 32 + b'first' + b'z' * 32
        b = b'a' * 32 + b'other' + b'z' * 32
        with patch.object(core, 'thumbnail', side_effect=lambda raw: raw[32:-32]) as render:
            self.assertEqual(cache.render(a), b'first')
            self.assertEqual(cache.render(b), b'other')
            self.assertEqual(cache.render(b), b'other')
            self.assertEqual(cache.render(a), b'first')
            self.assertEqual(render.call_count, 3)
        self.assertEqual(len(cache.entries), 1)
        self.assertEqual(cache.bytes, len(a) + 5)

    def test_cached_cover_cannot_authorize_changed_track(self):
        paths = [audio(self.root / f'{i}.wav', picture('red')) for i in range(2)]
        expected = core.inspect_track(paths[0])
        original = core._BatchArtwork.render
        calls = 0
        def change_after_hit(cache, raw):
            nonlocal calls
            result = original(cache, raw)
            calls += 1
            if calls == 2:
                paths[1].write_bytes(b'changed')
            return result
        observations = core.InspectionCache()
        with patch.object(core._BatchArtwork, 'render', change_after_hit), \
                patch.object(core, 'thumbnail', wraps=core.thumbnail) as render:
            self.assertEqual(core.inspect_batch(paths, cache=observations), ([expected], 1))
            self.assertEqual(render.call_count, 1)
        self.assertEqual(len(observations.entries), 1)

    def test_folder_import_preserves_paths_and_order(self):
        paths = [audio(self.root / name, picture('red')) for name in ('b.wav', 'A.wav', 'a.wav')]
        ordered = sorted(paths, key=lambda path: (path.name.casefold(), path.name))
        expected = [core.inspect_track(path) for path in ordered]
        with patch.object(core, 'thumbnail', wraps=core.thumbnail) as render:
            self.assertEqual(core.inspect_folder(self.root), (expected, 0))
            self.assertEqual(render.call_count, 1)

    def test_entry_and_payload_budget(self):
        cache = core._BatchArtwork(max_entries=2, max_bytes=12)
        with patch.object(core, 'thumbnail', return_value=b'jpeg') as render:
            for art in (b'a', b'b', b'a', b'c', b'b'):
                self.assertEqual(cache.render(art), b'jpeg')
            self.assertEqual(render.call_count, 4)
            self.assertLessEqual(cache.bytes, 12)
            self.assertLessEqual(len(cache.entries), 2)
            cache.render(b'x' * 12)
            cache.render(b'x' * 12)
            self.assertEqual(render.call_count, 6)
            self.assertLessEqual(cache.bytes, 12)


if __name__ == '__main__':
    unittest.main()
