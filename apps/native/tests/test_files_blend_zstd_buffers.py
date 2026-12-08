"""Real Zstandard streaming: each input chunk needs only one native buffer."""
import ctypes
import random
import struct
import unittest
from unittest.mock import patch

from apps.native import files_blend_compressed as blend
from apps.native.files_blend_preview import extract_thumbnail


def zstd(data):
    lib = blend._zstd_library()
    lib.ZSTD_compressBound.argtypes = [ctypes.c_size_t]
    lib.ZSTD_compressBound.restype = ctypes.c_size_t
    lib.ZSTD_compress.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int]
    lib.ZSTD_compress.restype = ctypes.c_size_t
    output = ctypes.create_string_buffer(lib.ZSTD_compressBound(len(data)))
    size = lib.ZSTD_compress(output, len(output), data, len(data), 3)
    if lib.ZSTD_isError(size):
        raise RuntimeError('fixture compression failed')
    return output.raw[:size]


def fixture(skip=0):
    header = b'BLENDER17-01v0405'
    rend = struct.pack('<4siQqq', b'REND', 0, 0, skip, 1) + bytes(skip)
    pixels = bytes(range(256)) * 256
    thumb = struct.pack('<4siQqqii', b'TEST', 0, 0, 8 + len(pixels), 1, 128, 128) + pixels
    return header + rend + thumb


class ZstdBufferTests(unittest.TestCase):
    def test_large_skipped_block_allocates_input_once_per_read(self):
        data = fixture(8 * 1024 * 1024)
        # Unread scene bytes keep the first compressed chunk substantially full
        # even while the REND payload expands through many output chunks.
        encoded = zstd(data + random.Random(42).randbytes(blend.CHUNK * 3))
        reads = []

        def read_at(offset, count):
            reads.append((offset, count))
            return encoded[offset:offset + count]

        expected = extract_thumbnail(lambda off, count: data[off:off + count], len(data))
        with patch.object(blend.ctypes, 'create_string_buffer', wraps=ctypes.create_string_buffer) as allocate:
            result = blend.read_blend_thumbnail(read_at, len(encoded))
        self.assertEqual(result, dict(expected, blendCompression='zstd'))
        input_reads = [count for _, count in reads[1:]]
        input_allocations = [args[0] for args, _ in allocate.call_args_list if isinstance(args[0], bytes)]
        self.assertEqual(len(input_allocations), len(input_reads))
        self.assertLess(sum(input_reads), len(encoded))

    def test_concatenated_frames_cross_input_and_output_boundaries(self):
        data = fixture(blend.CHUNK * 2 + 7)
        encoded = b''.join(zstd(data[i:i + 65539]) for i in range(0, len(data), 65539))
        expected = extract_thumbnail(lambda off, count: data[off:off + count], len(data))
        self.assertEqual(blend.read_blend_thumbnail(lambda off, count: encoded[off:off + count], len(encoded)),
                         dict(expected, blendCompression='zstd'))

    def test_incompressible_prefix_refills_input_buffer(self):
        data = fixture(3 * blend.CHUNK)
        start = 17 + 32
        data = data[:start] + random.Random(7).randbytes(3 * blend.CHUNK) + data[start + 3 * blend.CHUNK:]
        encoded = zstd(data)
        expected = extract_thumbnail(lambda off, count: data[off:off + count], len(data))
        self.assertEqual(blend.read_blend_thumbnail(lambda off, count: encoded[off:off + count], len(encoded)),
                         dict(expected, blendCompression='zstd'))
        with self.assertRaises(ValueError):
            truncated = encoded[:len(encoded)//2]
            blend.read_blend_thumbnail(lambda off, count: truncated[off:off + count], len(truncated))


if __name__ == '__main__':
    unittest.main()
