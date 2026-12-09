"""Cancel a preview between bounded decoder/encoder steps, not just reads."""
import gzip
import os
from pathlib import Path
import random
import struct
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

from apps.native import files_blend_compressed as compressed
from apps.native import files_blend_preview as blend
from apps.native.files_preview import file_identity, read_preview

from test_files_blend_compressed import zstd


def fixture(skip=0, width=1, height=1, pixels=None):
    if pixels is None:
        pixels = bytes((17, 129, 43, 255)) * (width * height)
    return (b'BLENDER17-01v0405'
            + struct.pack('<4siQqq', b'REND', 0, 0, skip, 1) + bytes(skip)
            + struct.pack('<4siQqqii', b'TEST', 0, 0, len(pixels) + 8, 1, width, height)
            + pixels)


class BlendCancellationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / '작업.blend'
        self.cancelled = False

    def preview(self):
        return read_preview(str(self.path), file_identity(self.path.stat()),
                            cancelled=lambda: self.cancelled)

    def test_cancel_in_already_buffered_compressed_render_block(self):
        plain = fixture(skip=8 * 1024 * 1024)
        for name, encode in (('gzip', gzip.compress), ('zstd', zstd)):
            with self.subTest(compression=name):
                data = encode(plain)
                self.assertLess(len(data), compressed.CHUNK)
                self.path.write_bytes(data)
                self.cancelled = False
                chunks, closed = [], []
                decoder = getattr(compressed, '_' + name + '_chunks')

                def observe(source):
                    try:
                        with closing(decoder(source)) as stream:
                            for chunk in stream:
                                chunks.append(len(chunk))
                                self.cancelled = True
                                yield chunk
                    finally:
                        closed.append(True)

                before = len(os.listdir('/proc/self/fd'))
                with patch.object(compressed, '_' + name + '_chunks', observe):
                    with self.assertRaisesRegex(ValueError, 'preview cancelled'):
                        self.preview()
                self.assertEqual(len(chunks), 1)
                self.assertEqual(closed, [True])
                self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_cancel_during_png_encoding_stops_remaining_row_batches(self):
        self.path.write_bytes(fixture(width=1024, height=1024))
        real = blend.zlib.compressobj
        batches = []

        class Encoder:
            def __init__(inner, *args):
                inner.encoder = real(*args)

            def compress(inner, data):
                batches.append(len(data))
                self.cancelled = True
                return inner.encoder.compress(data)

            def flush(inner):
                self.fail('cancelled PNG must not be finalized')

        with patch.object(blend.zlib, 'compressobj', Encoder):
            with self.assertRaisesRegex(ValueError, 'preview cancelled'):
                self.preview()
        self.assertEqual(batches, [64 * (1024 * 4 + 1)])

    def test_cancel_after_small_png_is_not_published(self):
        self.path.write_bytes(fixture())
        real = blend._png_chunk

        def chunk(kind, data):
            result = real(kind, data)
            if kind == b'IEND':
                self.cancelled = True
            return result

        with patch.object(blend, '_png_chunk', side_effect=chunk):
            with self.assertRaisesRegex(ValueError, 'preview cancelled'):
                self.preview()

    def test_valid_plain_and_compressed_results_unchanged(self):
        plain = fixture(skip=compressed.CHUNK + 7, width=129, height=129,
                        pixels=random.Random(7).randbytes(129 * 129 * 4))
        for encode in (lambda data: data, gzip.compress, zstd):
            self.path.write_bytes(encode(plain))
            expected = read_preview(str(self.path), file_identity(self.path.stat()))
            self.assertEqual(self.preview(), expected)


if __name__ == '__main__':
    unittest.main()
