"""Bounded read-only preview input; no Qt or external application needed."""
import codecs
import os
import re
import stat
import struct
from contextlib import contextmanager
from pathlib import Path

from .files_blend_compressed import read_blend_thumbnail

# Preview accepts tab, LF and CR; keep its existing C0-only policy.
BINARY_TEXT = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f]')
TEXT_LIMIT = 64 * 1024
IMAGE_LIMIT = 16 * 1024 * 1024
TEXT_SUFFIXES = frozenset({'.txt', '.md', '.markdown', '.log', '.csv', '.json', '.py',
                           '.js', '.qml', '.rs', '.toml', '.yaml', '.yml', '.ini', '.xml', '.html', '.css',
                           '.obj', '.mtl', '.gltf', '.usda'})
IMAGE_SUFFIXES = frozenset({'.png', '.jpg', '.jpeg'})


class PreviewPathChanged(ValueError):
    """The readable descriptor or its pathname no longer matches the scan."""

def check_preview_cancel(cancelled):
    if cancelled is not None and cancelled():
        raise ValueError('preview cancelled')


def file_identity(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def verify_path_identity(path, expected):
    """The requested name must still resolve to the scanned regular file."""
    info = os.lstat(path)
    if not stat.S_ISREG(info.st_mode) or file_identity(info) != expected:
        raise PreviewPathChanged('file changed')


def document_suffix(path):
    # Directory scans already supply ordinary POSIX path strings. Avoid
    # constructing a Path just to inspect the last component. Keep pathlib
    # for dot names, trailing separators and other unusual/pathlike inputs.
    if type(path) is str:
        name = path.rpartition('/')[2]
        if name and name[0] != '.' and name[-1] != '.':
            dot = name.rfind('.')
            return name[dot:].casefold() if dot >= 0 else ''
    return Path(path).suffix.casefold()


def preview_kind(path):
    suffix = document_suffix(path)
    if suffix in TEXT_SUFFIXES or suffix == '.glb':
        return 'text'
    if suffix in IMAGE_SUFFIXES:
        return 'image'
    if suffix == '.blend':
        return 'blend'
    return ''


@contextmanager
def verified_file(path, expected):
    """Pin an ordinary file and check its identity before and after use."""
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
            # A renamed ancestor can leave the pinned inode unchanged.
            verify_path_identity(path, expected)
        finally:
            os.close(fd)
    finally:
        os.close(pinned)


def read_exact(fd, count, *, offset=None, cancelled=None):
    """Read a caller-bounded byte count at the cursor or offset, rejecting early EOF."""
    if count == 0:
        return b''
    chunks = []
    remaining = count
    while remaining:
        check_preview_cancel(cancelled)
        # A complete first read can be returned directly. After a short
        # read, or when checking cancellation, request at most one chunk.
        read_size = min(remaining, 65536) if cancelled is not None or chunks else remaining
        if offset is None:
            chunk = os.read(fd, read_size)
        else:
            chunk = os.pread(fd, read_size, offset + (count - remaining))
        if not chunk:
            raise ValueError('file ended before expected read boundary')
        if len(chunk) == count:
            return chunk
        chunks.append(chunk)
        remaining -= len(chunk)
    return b''.join(chunks)


def glb_json_length(fd, size):
    """Read only the GLB 2.0 header and first (JSON) chunk header."""
    header = read_exact(fd, 20)
    magic, version, total, length, kind = struct.unpack('<4sIII4s', header)
    if (magic != b'glTF' or version != 2 or total != size or total % 4
            or kind != b'JSON' or length < 4 or length % 4 or length > total - 20
            or 0 < total - 20 - length < 8):
        raise ValueError('invalid glb header')
    return length


def read_preview(path, expected, *, cancelled=None):
    """Pin the inode before opening it for reading; never open a special file."""
    check_preview_cancel(cancelled)
    kind = preview_kind(path)
    glb = Path(path).suffix.casefold() == '.glb'
    if not kind:
        raise ValueError('unsupported preview')
    with verified_file(path, expected) as (fd, before):
        if kind == 'blend':
            check_cancel = None if cancelled is None else lambda: check_preview_cancel(cancelled)
            result = read_blend_thumbnail(
                lambda offset, count: read_exact(fd, count, offset=offset, cancelled=cancelled),
                before.st_size, check_cancel=check_cancel)
        else:
            if kind == 'image' and before.st_size > IMAGE_LIMIT:
                raise ValueError('image too large')
            limit = TEXT_LIMIT if kind == 'text' else IMAGE_LIMIT
            available = glb_json_length(fd, before.st_size) if glb else before.st_size
            data = read_exact(fd, min(limit + 1, available), cancelled=cancelled)
    check_preview_cancel(cancelled)
    if kind == 'blend':
        return result
    if kind == 'image':
        if len(data) > IMAGE_LIMIT:
            raise ValueError('image too large')
        suffix = Path(path).suffix.casefold()
        if suffix == '.png' and data.startswith(b'\x89PNG\r\n\x1a\n'):
            return {'kind': 'image', 'format': 'png', 'data': data}
        if suffix in ('.jpg', '.jpeg') and data.startswith(b'\xff\xd8\xff'):
            return {'kind': 'image', 'format': 'jpeg', 'data': data}
        raise ValueError('unsupported image content')
    # GLB preview is raw JSON text, not a scene loader or JSON validator.
    if glb and not data.lstrip(b' \t\r\n').startswith(b'{'):
        raise ValueError('invalid glb JSON prefix')
    truncated = len(data) > TEXT_LIMIT
    # A prefix can end in the middle of a UTF-8 code point. Only tolerate
    # that final incomplete sequence when we explicitly truncated the file.
    text = codecs.getincrementaldecoder('utf-8-sig')().decode(data[:TEXT_LIMIT], final=not truncated)
    if BINARY_TEXT.search(text):
        raise ValueError('binary content')
    return {'kind': 'text', 'text': text, 'truncated': truncated}


def channel_png(pixels, width, height, mode):
    """Encode one straight RGBA8 channel as a bounded opaque grayscale PNG."""
    import zlib

    if mode not in ('r', 'g', 'b', 'a') or not (1 <= width <= 1024 and 1 <= height <= 1024):
        raise ValueError('invalid channel')
    if len(pixels) != width * height * 4:
        raise ValueError('invalid RGBA size')
    channel = 'rgba'.index(mode)
    compressor = zlib.compressobj(1)
    compressed = []
    # Match the saved BLEND encoder's bounded 64-row working set. Keep
    # filter bytes, pixel order and compression level unchanged.
    for first in range(0, height, 64):
        end = min(first + 64, height)
        samples = pixels[first * width * 4 + channel:end * width * 4:4]
        raw = b''.join(b'\0' + samples[i:i + width] for i in range(0, len(samples), width))
        compressed.append(compressor.compress(raw))
    compressed.append(compressor.flush())

    def chunk(kind, data):
        return b''.join((struct.pack('>I', len(data)), kind, data,
                         struct.pack('>I', zlib.crc32(data, zlib.crc32(kind)))))

    return b''.join((b'\x89PNG\r\n\x1a\n',
                     chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 0, 0, 0, 0)),
                     chunk(b'IDAT', b''.join(compressed)), chunk(b'IEND', b'')))


def preview_for_display(path, expected, result):
    """Check a completed explicit preview before publishing it to the UI."""
    verify_path_identity(path, expected)
    return dict(result, name=Path(path).name)
