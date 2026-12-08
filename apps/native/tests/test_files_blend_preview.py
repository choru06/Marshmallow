import os
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from apps.native.files_blend_preview import extract_thumbnail, MAX_BLOCKS, MAX_PREFIX


def fixture(layout='modern', width=1, height=2, pixels=b'\xff\0\0\xff\0\0\xff\xff'):
    endian = '>' if layout == 'big' else '<'
    if layout == 'modern':
        header = b'BLENDER17-01v0500'
        block = lambda code, data: struct.pack('<4siQqq', code, 0, 0, len(data), 1) + data
    else:
        pointer = b'_' if layout == '32' else b'-'
        header = b'BLENDER' + pointer + (b'V' if layout == 'big' else b'v') + b'403'
        fmt = endian + ('4siIii' if layout == '32' else '4siQii')
        block = lambda code, data: struct.pack(fmt, code, len(data), 0, 0, 1) + data
    return header + block(b'REND', b'1234') + block(b'TEST', struct.pack(endian + 'ii', width, height) + pixels)


def parse(data):
    return extract_thumbnail(lambda off, count: data[off:off + count], len(data))


class BlendPreviewTests(unittest.TestCase):
    def test_layouts_and_orientation(self):
        for layout in ('modern', '32', '64', 'big'):
            result = parse(fixture(layout))
            self.assertEqual((result['width'], result['height']), (1, 2))
            self.assertEqual(result['blendVersion'], '5.0' if layout == 'modern' else '4.3')
            png = result['data']
            self.assertEqual(png[:8], b'\x89PNG\r\n\x1a\n')
            pos = png.index(b'IDAT')
            length = struct.unpack_from('>I', png, pos - 4)[0]
            self.assertEqual(zlib.decompress(png[pos + 4:pos + 4 + length]), b'\0\0\0\xff\xff\0\xff\0\0\xff')

    def test_invalid_headers_compression_and_missing(self):
        for data in (b'\x1f\x8b' + b'0'*30, b'\x28\xb5\x2f\xfd' + b'0'*30,
                     fixture().replace(b'17-01', b'17-02'), fixture().replace(b'TEST', b'GLOB'), fixture()[:10]):
            with self.assertRaises(ValueError):
                parse(data)

    def test_invalid_shape_or_length(self):
        for data in (fixture(width=-1), fixture(height=1025), fixture(width=2), fixture()[:-1],
                     fixture()[:33] + struct.pack('<q', -1) + fixture()[41:]):
            with self.assertRaises(ValueError):
                parse(data)

    def test_prefix_and_block_limits(self):
        header = b'BLENDER17-01v0500'
        block = struct.pack('<4siQqq', b'REND', 0, 0, 0, 1)
        with self.assertRaises(ValueError):
            parse(header + block * MAX_BLOCKS + fixture()[17:])
        huge = header + struct.pack('<4siQqq', b'REND', 0, 0, MAX_PREFIX, 1)
        with self.assertRaises(ValueError):
            extract_thumbnail(lambda off, count: huge[off:off+count], MAX_PREFIX * 10)

    def test_large_scene_reads_only_thumbnail(self):
        data = fixture()
        reads = []
        def read(off, count):
            reads.append((off, count))
            return data[off:off + count]
        result = extract_thumbnail(read, 8 * 1024**3)
        self.assertEqual(result['width'], 1)
        self.assertLessEqual(sum(count for _, count in reads), len(data))
