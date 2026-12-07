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
            # A normal image fits in one bytes object, avoiding a second
            # full-size allocation in join(). Keep bounded short-read fallback.
            read_size = max(65536, before.st_size + 1) if kind == 'image' else 65536
            while remaining:
                chunk = os.read(fd, min(remaining, read_size))
                read_size = 65536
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
