"""Bounded read-only preview input; no Qt or external application needed."""
import codecs
import os
import stat
from pathlib import Path

TEXT_LIMIT = 64 * 1024
IMAGE_LIMIT = 16 * 1024 * 1024
TEXT_SUFFIXES = frozenset({'.txt', '.md', '.markdown', '.log', '.csv', '.json', '.py',
                           '.js', '.qml', '.rs', '.toml', '.yaml', '.yml', '.ini', '.xml', '.html', '.css'})
IMAGE_SUFFIXES = frozenset({'.png', '.jpg', '.jpeg'})


def file_identity(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def preview_kind(path):
    suffix = Path(path).suffix.casefold()
    if suffix in TEXT_SUFFIXES:
        return 'text'
    if suffix in IMAGE_SUFFIXES:
        return 'image'
    return ''


def read_preview(path, expected):
    """Pin the inode before opening it for reading; never open a special file."""
    kind = preview_kind(path)
    if not kind:
        raise ValueError('unsupported preview')
    # Linux O_PATH does not open a device or block on a FIFO. NOFOLLOW pins
    # a symlink itself, which is rejected by fstat before any content read.
    pinned = os.open(path, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        before = os.fstat(pinned)
        if not stat.S_ISREG(before.st_mode) or file_identity(before) != expected:
            raise ValueError('file changed')
        if kind == 'image' and before.st_size > IMAGE_LIMIT:
            raise ValueError('image too large')
        fd = os.open(f'/proc/self/fd/{pinned}', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            if file_identity(os.fstat(fd)) != expected:
                raise ValueError('file changed')
            limit = TEXT_LIMIT if kind == 'text' else IMAGE_LIMIT
            chunks, remaining = [], limit + 1
            while remaining:
                chunk = os.read(fd, min(remaining, 65536))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            if file_identity(os.fstat(fd)) != expected:
                raise ValueError('file changed')
        finally:
            os.close(fd)
    finally:
        os.close(pinned)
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


def image_preview_info(width, height, preview_width, preview_height, file_bytes, image_format, has_alpha):
    """Describe the verified input and the actual decoded preview separately."""
    from math import gcd

    if (any(type(value) is not int or value < 1 for value in
            (width, height, preview_width, preview_height, file_bytes))
            or width * height > 16_000_000 or max(preview_width, preview_height) > 1024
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
