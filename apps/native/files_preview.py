"""Bounded read-only preview input; no Qt or external application needed."""
import codecs
import os
import stat
import struct
from contextlib import contextmanager
from pathlib import Path

from .files_blend_compressed import read_blend_thumbnail

TEXT_LIMIT = 64 * 1024
IMAGE_LIMIT = 16 * 1024 * 1024
TEXT_SUFFIXES = frozenset({'.txt', '.md', '.markdown', '.log', '.csv', '.json', '.py',
                           '.js', '.qml', '.rs', '.toml', '.yaml', '.yml', '.ini', '.xml', '.html', '.css',
                           '.obj', '.mtl', '.gltf', '.usda'})
IMAGE_SUFFIXES = frozenset({'.png', '.jpg', '.jpeg'})


def file_identity(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def verify_path_identity(path, expected):
    """The requested name must still resolve to the scanned regular file."""
    info = os.lstat(path)
    if not stat.S_ISREG(info.st_mode) or file_identity(info) != expected:
        raise ValueError('file changed')


def preview_kind(path):
    suffix = Path(path).suffix.casefold()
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
            raise ValueError('file changed')
        fd = os.open(f'/proc/self/fd/{pinned}', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            if file_identity(os.fstat(fd)) != expected:
                raise ValueError('file changed')
            yield fd, before
            if file_identity(os.fstat(fd)) != expected:
                raise ValueError('file changed')
            # A renamed ancestor can leave the pinned inode unchanged.
            verify_path_identity(path, expected)
        finally:
            os.close(fd)
    finally:
        os.close(pinned)


def read_bounded(fd, count, *, offset=None):
    """Read at most count bytes, continuing short reads until EOF or the cap."""
    if count == 0:
        return b''

    def read(remaining, consumed):
        if offset is None:
            return os.read(fd, remaining)
        return os.pread(fd, remaining, offset + consumed)

    first = read(count, 0)
    if not first or len(first) == count:
        return first
    data = bytearray(first)
    while len(data) < count:
        chunk = read(count - len(data), len(data))
        if not chunk:
            break
        data.extend(chunk)
    return bytes(data)


def glb_json_length(fd, size):
    """Read only the GLB 2.0 header and first (JSON) chunk header."""
    header = read_bounded(fd, 20)
    if len(header) != 20:
        raise ValueError('truncated glb header')
    magic, version, total, length, kind = struct.unpack('<4sIII4s', header)
    if (magic != b'glTF' or version != 2 or total != size or total % 4
            or kind != b'JSON' or length < 4 or length % 4 or length > total - 20
            or 0 < total - 20 - length < 8):
        raise ValueError('invalid glb header')
    return length


def read_preview(path, expected):
    """Pin the inode before opening it for reading; never open a special file."""
    kind = preview_kind(path)
    glb = Path(path).suffix.casefold() == '.glb'
    if not kind:
        raise ValueError('unsupported preview')
    with verified_file(path, expected) as (fd, before):
        if kind == 'blend':
            return read_blend_thumbnail(lambda offset, count: read_bounded(fd, count, offset=offset), before.st_size)
        if kind == 'image' and before.st_size > IMAGE_LIMIT:
            raise ValueError('image too large')
        limit = TEXT_LIMIT if kind == 'text' else IMAGE_LIMIT
        remaining = min(limit + 1, glb_json_length(fd, before.st_size)) if glb else limit + 1
        chunks = []
        while remaining:
            chunk = os.read(fd, min(remaining, 65536))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        if glb and remaining:
            raise ValueError('truncated glb JSON')
        if not glb and limit + 1 - remaining < min(before.st_size, limit + 1):
            raise ValueError('truncated preview input')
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
    # GLB preview is raw JSON text, not a scene loader or JSON validator.
    if glb and not data.lstrip(b' \t\r\n').startswith(b'{'):
        raise ValueError('invalid glb JSON prefix')
    truncated = len(data) > TEXT_LIMIT
    # A prefix can end in the middle of a UTF-8 code point. Only tolerate
    # that final incomplete sequence when we explicitly truncated the file.
    text = codecs.getincrementaldecoder('utf-8-sig')().decode(data[:TEXT_LIMIT], final=not truncated)
    if any(ord(c) < 32 and c not in '\n\r\t' for c in text):
        raise ValueError('binary content')
    return {'kind': 'text', 'text': text, 'truncated': truncated}


def preview_for_display(path, expected, result):
    """Check a completed explicit preview before publishing it to the UI."""
    verify_path_identity(path, expected)
    return dict(result, name=Path(path).name)
