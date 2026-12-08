"""Bounded read-only preview input; no Qt or external application needed."""
import codecs
import os
import stat
from contextlib import contextmanager
from pathlib import Path

TEXT_LIMIT = 64 * 1024
IMAGE_LIMIT = 16 * 1024 * 1024
MAX_FULL_PIXELS = 4096 * 4096
MAX_JPEG_EDGE = 8192
MAX_PNG_EDGE = 8192
MAX_PREVIEW_EDGE = 1024
TEXT_SUFFIXES = frozenset({'.txt', '.md', '.markdown', '.log', '.csv', '.json', '.py',
                           '.js', '.qml', '.rs', '.toml', '.yaml', '.yml', '.ini', '.xml', '.html', '.css'})
IMAGE_SUFFIXES = frozenset({'.png', '.jpg', '.jpeg'})


def file_identity(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


class PreviewPathChanged(ValueError):
    """A previously verified file no longer matches its requested path."""


def verify_path_identity(path, expected):
    try:
        info = os.lstat(path)
    except OSError as error:
        raise PreviewPathChanged('file changed') from error
    if not stat.S_ISREG(info.st_mode) or file_identity(info) != expected:
        raise PreviewPathChanged('file changed')


def preview_kind(path):
    suffix = Path(path).suffix.casefold()
    if suffix in TEXT_SUFFIXES:
        return 'text'
    if suffix in IMAGE_SUFFIXES:
        return 'image'
    return ''


@contextmanager
def verified_file(path, expected):
    """Pin a regular file, check read access, then verify inode and path again."""
    pinned = os.open(path, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        before = os.fstat(pinned)
        if not stat.S_ISREG(before.st_mode) or file_identity(before) != expected:
            raise PreviewPathChanged('file changed')
        fd = os.open(f'/proc/self/fd/{pinned}', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            if file_identity(os.fstat(fd)) != expected:
                raise PreviewPathChanged('file changed')
            yield fd, before
            if file_identity(os.fstat(fd)) != expected:
                raise PreviewPathChanged('file changed')
            verify_path_identity(path, expected)
        finally:
            os.close(fd)
    finally:
        os.close(pinned)


def read_preview(path, expected, *, cancelled=None):
    """Pin the inode before opening it for reading; never open a special file."""
    if cancelled is not None and cancelled():
        raise ValueError('preview cancelled')
    kind = preview_kind(path)
    if not kind:
        raise ValueError('unsupported preview')
    with verified_file(path, expected) as (fd, before):
        if kind == 'image' and before.st_size > IMAGE_LIMIT:
            raise ValueError('image too large')
        limit = TEXT_LIMIT if kind == 'text' else IMAGE_LIMIT
        chunks, remaining = [], limit + 1
        while remaining:
            if cancelled is not None and cancelled():
                raise ValueError('preview cancelled')
            chunk = os.read(fd, min(remaining, 65536))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
    if cancelled is not None and cancelled():
        raise ValueError('preview cancelled')
    data = b''.join(chunks)
    if kind == 'image':
        if len(data) > IMAGE_LIMIT:
            raise ValueError('image too large')
        suffix = Path(path).suffix.casefold()
        if suffix == '.png' and data.startswith(b'\x89PNG\r\n\x1a\n'):
            return {'kind': 'image', 'format': 'png', 'data': data}
        if suffix in ('.jpg', '.jpeg') and data.startswith(b'\xff\xd8\xff'):
            return {'kind': 'image', 'format': 'jpeg', 'data': data}
        raise ValueError('unsupported image content')
    truncated = len(data) > TEXT_LIMIT
    # A prefix can end in the middle of a UTF-8 code point. Only tolerate
    # that final incomplete sequence when we explicitly truncated the file.
    text = codecs.getincrementaldecoder('utf-8-sig')().decode(data[:TEXT_LIMIT], final=not truncated)
    if any(ord(c) < 32 and c not in '\n\r\t' for c in text):
        raise ValueError('binary content')
    return {'kind': 'text', 'text': text, 'truncated': truncated}


def channel_png(pixels, width, height, mode):
    """Encode one straight RGBA8 channel as a bounded opaque grayscale PNG."""
    import struct
    import zlib

    if mode not in ('r', 'g', 'b', 'a') or not (1 <= width <= 1024 and 1 <= height <= 1024):
        raise ValueError('invalid channel')
    if len(pixels) != width * height * 4:
        raise ValueError('invalid RGBA size')
    samples = pixels['rgba'.index(mode)::4]
    raw = b''.join(b'\0' + samples[i:i + width] for i in range(0, len(samples), width))

    def chunk(kind, data):
        return (struct.pack('>I', len(data)) + kind + data
                + struct.pack('>I', zlib.crc32(kind + data)))

    return (b'\x89PNG\r\n\x1a\n'
            + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 0, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw, 1))
            + chunk(b'IEND', b''))


def image_preview_info(width, height, preview_width, preview_height, file_bytes, image_format, has_alpha, *, streamed_png=False):
    """Describe the verified input and the actual decoded preview separately."""
    from math import gcd

    if (any(type(value) is not int or value < 1 for value in
            (width, height, preview_width, preview_height, file_bytes))
            or not (preview_dimensions_allowed(width, height, image_format, True, True)
                    or (streamed_png and image_format == 'png' and max(width, height) <= MAX_PNG_EDGE))
            or max(preview_width, preview_height) > MAX_PREVIEW_EDGE
            or file_bytes > IMAGE_LIMIT or image_format not in ('png', 'jpeg')
            or type(has_alpha) is not bool):
        raise ValueError('invalid image metadata')
    if file_bytes < 1000:
        label = f'{file_bytes} B'
    elif round(file_bytes / 1000, 2) < 1000:
        label = f'{file_bytes / 1000:.2f}'.rstrip('0').rstrip('.') + ' KB'
    else:
        label = f'{file_bytes / 1000000:.2f}'.rstrip('0').rstrip('.') + ' MB'
    divisor = gcd(width, height)
    return {'format': image_format.upper(), 'fileBytes': file_bytes,
            'fileSizeLabel': label, 'aspectRatio': f'{width // divisor}:{height // divisor}',
            'previewWidth': preview_width, 'previewHeight': preview_height,
            'previewHasAlpha': has_alpha,
            'powerOfTwo': (width & (width - 1)) == 0 and (height & (height - 1)) == 0}


def preview_dimensions_allowed(width, height, image_format, native_scaled=False, single_scan=False):
    """Only admit larger JPEGs when the decoder and scan layout permit scaled reading."""
    if (type(width) is not int or type(height) is not int or min(width, height) < 1
            or image_format not in ('png', 'jpeg')):
        return False
    if width * height <= MAX_FULL_PIXELS:
        return True
    return (image_format == 'jpeg' and native_scaled and single_scan
            and max(width, height) <= MAX_JPEG_EDGE)


def jpeg_single_scan_dimensions(data):
    """Conservative gate, not a JPEG validator: one 8-bit baseline scan, all components.

    Large progressive/multi-scan JPEGs may need full-size coefficient buffers.
    Walk marker boundaries without copying the compressed image or decoding pixels.
    Qt still validates and decodes the actual image.
    """
    if not data.startswith(b'\xff\xd8') or len(data) > IMAGE_LIMIT:
        return None
    pos, dimensions, components = 2, None, None
    # Bound header marker work, including malicious zero-payload segments.
    for _ in range(4096):
        if pos >= len(data) or data[pos] != 255:
            return None
        while pos < len(data) and data[pos] == 255:
            pos += 1
        if pos + 3 > len(data):
            return None
        marker = data[pos]
        length = int.from_bytes(data[pos + 1:pos + 3], 'big')
        start, end = pos + 3, pos + 1 + length
        if length < 2 or end > len(data):
            return None
        if marker == 0xc0:
            if dimensions is not None or end - start < 6 or data[start] != 8:
                return None
            height = int.from_bytes(data[start + 1:start + 3], 'big')
            width = int.from_bytes(data[start + 3:start + 5], 'big')
            count = data[start + 5]
            if not width or not height or count not in (1, 3) or end - start != 6 + 3 * count:
                return None
            components = set(data[start + 6:end:3])
            if len(components) != count:
                return None
            dimensions = (width, height)
        elif marker == 0xda:
            if dimensions is None or end - start != 4 + 2 * len(components):
                return None
            count = data[start]
            if (count != len(components) or set(data[start + 1:end - 3:2]) != components
                    or data[end - 3:end] != b'\x00\x3f\x00'):
                return None
            pos = end
            break
        elif marker not in (0xc4, 0xdb, 0xdd, 0xfe) and not 0xe0 <= marker <= 0xef:
            return None
        pos = end
    else:
        return None
    # Only byte stuffing, restart markers and a terminal EOI may follow SOS.
    # A second scan or other coding mode is deliberately not admitted.
    while pos < len(data):
        pos = data.find(b'\xff', pos)
        if pos < 0:
            return None
        while pos < len(data) and data[pos] == 255:
            pos += 1
        if pos == len(data):
            return None
        marker = data[pos]
        pos += 1
        if marker == 0xd9:
            return dimensions if pos == len(data) else None
        if marker != 0 and not 0xd0 <= marker <= 0xd7:
            return None
    return None
