"""JPEG scaled-decode gate preserves the legacy marker grammar."""
import itertools
import random
import struct
import unittest
from io import BytesIO
from PIL import Image
from apps.native.files_preview import jpeg_single_scan_dimensions, IMAGE_LIMIT


def header(width=4608, height=4096):
    return (b'\xff\xd8\xff\xc0' + struct.pack('>H B H H B BBB', 11, 8, height, width, 1, 1, 0x11, 0)
            + b'\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00')


def entropy_reference(payload):
    pos = 0
    while pos < len(payload):
        pos = payload.find(b'\xff', pos)
        if pos < 0:
            return False
        while pos < len(payload) and payload[pos] == 255:
            pos += 1
        if pos == len(payload):
            return False
        marker = payload[pos]
        pos += 1
        if marker == 0xd9:
            return pos == len(payload)
        if marker != 0 and not 0xd0 <= marker <= 0xd7:
            return False
    return False


class JpegGateTests(unittest.TestCase):
    def test_entropy_exhaustive_small_alphabet_and_all_markers(self):
        prefix = header()
        alphabet = (0, 1, 0xff, 0xd0, 0xd7, 0xd9, 0xda)
        for length in range(6):
            for words in itertools.product(alphabet, repeat=length):
                body = bytes(words)
                expected = (4608,4096) if entropy_reference(body) else None
                self.assertEqual(jpeg_single_scan_dimensions(prefix+body), expected)
        for marker in range(256):
            for tail in (b'', b'\xff\xd9', b'x', b'\xff\xff\xd9'):
                body = b'\xff\xff'+bytes([marker])+tail
                self.assertEqual(jpeg_single_scan_dimensions(prefix+body), (4608,4096) if entropy_reference(body) else None)

    def test_dense_stuffing_restart_and_fill(self):
        prefix = header()
        data = prefix + b'\xff\x00\xff\xff\xd7' * 100000 + b'\xff\xff\xd9'
        self.assertEqual(jpeg_single_scan_dimensions(data),(4608,4096))
        self.assertEqual(jpeg_single_scan_dimensions(bytearray(data)),(4608,4096))
        self.assertIsNone(jpeg_single_scan_dimensions(data+b'x'))
        self.assertIsNone(jpeg_single_scan_dimensions(prefix + b'\xff'*(1024*1024)))
        self.assertEqual(jpeg_single_scan_dimensions(prefix[:3]+b'\xff'*(1024*1024)+prefix[3:]+b'\xff\xd9'),(4608,4096))
        self.assertIsNone(jpeg_single_scan_dimensions(prefix+b'\xff\x00'* (IMAGE_LIMIT//2)+b'\xff\xd9'))

    def test_window_boundary_never_skips_a_marker(self):
        prefix = header()
        for offset in (65534,65535,65536,65537,131069,131070,131071):
            body = b'\xff\x00' + b'x' * (offset-2)
            for tail in (b'\xff\xd9',b'\xff\xda\xff\xd9',b'\xff\xff\xd9',b'\xff\x00\xff\xd9',b'\xff\xd9x',b'\xff'):
                payload = body + tail
                self.assertEqual(jpeg_single_scan_dimensions(prefix+payload),
                                 (4608,4096) if entropy_reference(payload) else None)

    def test_real_baseline_and_progressive_jpeg(self):
        rng = random.Random(82)
        for mode, channels in [('L',1),('RGB',3)]:
            image = Image.frombytes(mode,(641,479),rng.randbytes(641*479*channels))
            for progressive in (False,True):
                stream = BytesIO()
                image.save(stream, 'JPEG', quality=82, progressive=progressive)
                data = stream.getvalue()
                self.assertEqual(jpeg_single_scan_dimensions(data),None if progressive else (641,479))
                self.assertIsNone(jpeg_single_scan_dimensions(data[:-1]))
                self.assertIsNone(jpeg_single_scan_dimensions(data+b'x'))

if __name__ == '__main__':
    unittest.main()
