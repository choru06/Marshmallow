"""Bounded extraction of a saved Blender thumbnail, not a scene parser."""
import struct
import zlib

MAX_PREFIX = 16 * 1024 * 1024
MAX_EDGE = 1024
MAX_BLOCKS = 256


def _png_chunk(code, data):
    crc = zlib.crc32(data, zlib.crc32(code)) & 0xffffffff
    return b''.join((struct.pack('>I', len(data)), code, data, struct.pack('>I', crc)))


def _compress_rows(rgba, stride, check_cancel=None):
    # Blender stores RGBA rows bottom first; PNG stores top first.
    # Keep only 64 filtered rows at a time rather than materializing all
    # scanlines and their temporary row objects before compression.
    def rows(start, stop):
        return b''.join(b'\0' + rgba[y:y + stride] for y in range(start, stop, -stride))

    start = len(rgba) - stride
    if check_cancel is not None:
        check_cancel()
    if len(rgba) <= max(64 * stride, 128 * 128 * 4):
        return zlib.compress(rows(start, -1), 3)
    compressor = zlib.compressobj(3)
    chunks = []
    while start >= 0:
        if check_cancel is not None:
            check_cancel()
        stop = max(-1, start - 64 * stride)
        chunks.append(compressor.compress(rows(start, stop)))
        start -= 64 * stride
    if check_cancel is not None:
        check_cancel()
    chunks.append(compressor.flush())
    return b''.join(chunks)


def parse_header(read):
    """Read the supported 12/17-byte BLEND header via an exact bounded reader."""
    header = read(0, 12)
    if header[:7] != b'BLENDER':
        raise ValueError('compressed or unsupported blend file')
    if header[7:12] == b'17-01':
        tail = read(12, 5)
        if tail[:1] != b'v' or not tail[1:].isdigit():
            raise ValueError('unsupported blend header')
        version = int(tail[1:])
        offset, block_size, length_offset, length_type, endian = 17, 32, 16, 'q', '<'
    elif header[7:8] in (b'_', b'-') and header[8:9] in (b'v', b'V') and header[9:].isdigit():
        version = int(header[9:])
        endian = '<' if header[8:9] == b'v' else '>'
        offset, block_size, length_offset, length_type = 12, (20 if header[7:8] == b'_' else 24), 4, 'i'
    else:
        raise ValueError('unsupported blend header')
    return version, offset, block_size, length_offset, length_type, endian


def extract_thumbnail(read_at, size, *, check_cancel=None, raw_above=None):
    """read_at(offset, count) reads from a pinned regular file."""
    def read(offset, count):
        if offset < 0 or count < 0 or offset + count > size:
            # The file ends before its declared header or block.
            raise ValueError('truncated blend file')
        if offset + count > MAX_PREFIX:
            raise ValueError('thumbnail outside preview limit')
        data = read_at(offset, count)
        if len(data) != count:
            raise ValueError('truncated blend file')
        return data

    version, offset, block_size, length_offset, length_type, endian = parse_header(read)
    for _ in range(MAX_BLOCKS):
        block = read(offset, block_size)
        code = block[:4]
        length = struct.unpack_from(endian + length_type, block, length_offset)[0]
        offset += block_size
        if length < 0 or offset + length > min(size, MAX_PREFIX):
            raise ValueError('invalid blend block length')
        if code == b'REND':
            offset += length
            continue
        if code != b'TEST' or length < 8:
            raise ValueError('no saved thumbnail')
        width, height = struct.unpack(endian + 'ii', read(offset, 8))
        if not (1 <= width <= MAX_EDGE and 1 <= height <= MAX_EDGE):
            raise ValueError('thumbnail dimensions')
        if length != 8 + width * height * 4:
            raise ValueError('invalid thumbnail length')
        rgba = read(offset + 8, width * height * 4)
        if raw_above is not None and max(width, height) > raw_above:
            # This internal handoff is used only by the scaled thumbnail lane.
            # The original rows are bottom-up straight RGBA, not a PNG.
            if check_cancel is not None:
                check_cancel()
            return {'kind': 'image', 'format': 'rgba-bottom-up', 'data': rgba,
                    'blendVersion': f'{version // 100}.{version % 100}',
                    'width': width, 'height': height}
        stride = width * 4
        png = b''.join((b'\x89PNG\r\n\x1a\n',
                        _png_chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0)),
                        _png_chunk(b'IDAT', _compress_rows(rgba, stride, check_cancel)), _png_chunk(b'IEND', b'')))
        if check_cancel is not None:
            check_cancel()
        return {'kind': 'image', 'format': 'png', 'data': png,
                'blendVersion': f'{version // 100}.{version % 100}',
                'width': width, 'height': height}
    raise ValueError('too many blend blocks')
