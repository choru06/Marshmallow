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
# Separate full-raster decode bounds from the bounded scanline PNG path.
MAX_FULL_PIXELS = 4096 * 4096
MAX_JPEG_EDGE = 8192
MAX_PNG_EDGE = 8192
MAX_PREVIEW_EDGE = 1024
TEXT_SUFFIXES = frozenset({'.txt', '.md', '.markdown', '.log', '.csv', '.json', '.py',
                           '.js', '.qml', '.rs', '.toml', '.yaml', '.yml', '.ini', '.xml', '.html', '.css',
                           '.obj', '.mtl', '.gltf', '.usda'})
IMAGE_SUFFIXES = frozenset({'.png', '.jpg', '.jpeg'})


class PreviewPathChanged(ValueError):
    """The readable descriptor or its pathname no longer matches the scan."""


class PreviewError(ValueError):
    """A classified preview failure; the message keeps the historical text."""

    def __init__(self, code, detail):
        super().__init__(detail)
        self.code = code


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
    return _preview_kind_from_suffix(document_suffix(path))


def _preview_kind_from_suffix(suffix):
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


def read_preview(path, expected, *, cancelled=None, blend_raw_above=None):
    """Pin the inode before opening it for reading; never open a special file."""
    check_preview_cancel(cancelled)
    kind = preview_kind(path)
    glb = Path(path).suffix.casefold() == '.glb'
    if not kind:
        raise PreviewError('unsupported', 'unsupported preview')
    with verified_file(path, expected) as (fd, before):
        if kind == 'blend':
            check_cancel = None if cancelled is None else lambda: check_preview_cancel(cancelled)
            result = read_blend_thumbnail(
                lambda offset, count: read_exact(fd, count, offset=offset, cancelled=cancelled),
                before.st_size, check_cancel=check_cancel, raw_above=blend_raw_above)
        else:
            if kind == 'image' and before.st_size > IMAGE_LIMIT:
                # Decide from the pinned size; never read an oversized image.
                raise PreviewError('too-large', 'image too large')
            limit = TEXT_LIMIT if kind == 'text' else IMAGE_LIMIT
            available = glb_json_length(fd, before.st_size) if glb else before.st_size
            data = read_exact(fd, min(limit + 1, available), cancelled=cancelled)
    check_preview_cancel(cancelled)
    if kind == 'blend':
        return result
    if kind == 'image':
        if len(data) > IMAGE_LIMIT:
            raise PreviewError('too-large', 'image too large')
        suffix = Path(path).suffix.casefold()
        if suffix == '.png' and data.startswith(b'\x89PNG\r\n\x1a\n'):
            return {'kind': 'image', 'format': 'png', 'data': data}
        if suffix in ('.jpg', '.jpeg') and data.startswith(b'\xff\xd8\xff'):
            return {'kind': 'image', 'format': 'jpeg', 'data': data}
        raise PreviewError('corrupt', 'unsupported image content')
    # GLB preview is raw JSON text, not a scene loader or JSON validator.
    if glb and not data.lstrip(b' \t\r\n').startswith(b'{'):
        raise PreviewError('corrupt', 'invalid glb JSON prefix')
    truncated = len(data) > TEXT_LIMIT
    # A prefix can end in the middle of a UTF-8 code point. Only tolerate
    # that final incomplete sequence when we explicitly truncated the file.
    try:
        text = codecs.getincrementaldecoder('utf-8-sig')().decode(data[:TEXT_LIMIT], final=not truncated)
    except UnicodeDecodeError as error:
        raise PreviewError('encoding', 'text is not UTF-8') from error
    if BINARY_TEXT.search(text):
        raise PreviewError('not-text', 'binary content')
    return {'kind': 'text', 'text': text, 'truncated': truncated}


PREVIEW_MESSAGES = {
    'too-large': '파일이 미리보기 크기 한도보다 커서 내용을 끝까지 읽지 않았습니다. 다른 앱으로 열어 보세요.',
    'corrupt': '파일이 손상됐거나 내용이 확장자와 맞지 않아 미리 볼 수 없습니다.',
    'unsupported': '이 형식은 미리보기를 지원하지 않습니다. 다른 앱으로 열어 보세요.',
    'encoding': 'UTF-8 텍스트가 아니어서 미리 볼 수 없습니다. 다른 인코딩을 읽는 앱으로 열어 보세요.',
    'not-text': '텍스트가 아닌 데이터가 들어 있어 미리 볼 수 없습니다.',
    'no-thumbnail': 'BLEND 파일에 저장된 썸네일이 없습니다. Blender 같은 다른 앱으로 열어 보세요.',
    'changed': '파일이 변경됐거나 없어졌습니다. 새로고침 후 다시 확인하세요.',
    'permission': '파일을 읽을 권한이 없습니다.',
    'unreadable': '파일을 읽는 중 오류가 났습니다. 저장 장치 상태를 확인하세요.',
    'cancelled': '미리보기를 취소했습니다.',
}
# Historical ValueError texts from the preview decoders, matched by substring
# in this order. Anything else from a decoder means the content is malformed.
_PREVIEW_DETAILS = (
    ('preview cancelled', 'cancelled'),
    # The pinned file became shorter than its observed size while reading.
    ('file ended before', 'changed'),
    ('no saved thumbnail', 'no-thumbnail'),
    ('unsupported', 'unsupported'), ('unavailable', 'unsupported'),
    ('too large', 'too-large'), ('limit', 'too-large'), ('oversized', 'too-large'),
    ('too many', 'too-large'), ('image dimensions', 'too-large'),
)


def preview_error_code(error):
    """Map a preview exception to one stable code from PREVIEW_MESSAGES."""
    if isinstance(error, PreviewPathChanged):
        return 'changed'
    if isinstance(error, PreviewError) and error.code in PREVIEW_MESSAGES:
        return error.code
    if isinstance(error, (FileNotFoundError, NotADirectoryError)):
        return 'changed'
    if isinstance(error, PermissionError):
        return 'permission'
    if isinstance(error, OSError):
        return 'unreadable'
    if isinstance(error, UnicodeDecodeError):
        return 'encoding'
    detail = str(error)
    if isinstance(error, (ValueError, OverflowError, RuntimeError)):
        if detail == 'file changed' or detail == 'file unavailable':
            return 'changed'
        return next((code for text, code in _PREVIEW_DETAILS if text in detail), 'corrupt')
    return 'unreadable'


def preview_failure(name, error, *, open_with=None):
    """The UI's error result: existing kind/name/message plus code and openWith."""
    code = preview_error_code(error)
    if open_with is None:
        open_with = getattr(error, 'open_with', None)
    if not isinstance(open_with, dict):
        open_with = {'mime': '', 'apps': []}
    return {'kind': 'error', 'name': name, 'code': code,
            'message': PREVIEW_MESSAGES[code], 'openWith': open_with}


def attach_open_with(error, path, *, env=None):
    """Record installed alternatives on a failure, on the worker thread."""
    if preview_error_code(error) in ('cancelled', 'changed'):
        return error
    from .open_with import open_with_candidates

    try:
        error.open_with = open_with_candidates(path, env=env)
    except (AttributeError, TypeError):
        pass
    return error


def preview_with_alternatives(load, path, *args, **kwargs):
    """Run one preview load; on failure attach open-with candidates and re-raise."""
    try:
        return load(path, *args, **kwargs)
    except (OSError, ValueError, RuntimeError, OverflowError) as error:
        attach_open_with(error, path)
        raise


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


# A forbidden entropy marker is the last FF in a fill run followed by
# anything except stuffing, another FF, or a restart marker. No repeated
# regex quantifier: even a hostile all-FF run is scanned in linear time.
_JPEG_SCAN_MARKER = re.compile(rb'\xff[^\x00\xff\xd0-\xd7]')
_JPEG_NON_FILL = re.compile(rb'[^\xff]')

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
        pos += 1
        if pos < len(data) and data[pos] == 255:
            fill_end = _JPEG_NON_FILL.search(data, pos)
            if fill_end is None:
                return None
            pos = fill_end.start()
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
        # find() skips marker-free spans at native byte-search speed. Only
        # scan a bounded window starting at an actual marker; retain one
        # byte of overlap so a marker crossing a boundary is never missed.
        end = min(len(data), pos + 65536)
        match = _JPEG_SCAN_MARKER.search(data, pos, end)
        if match is not None:
            return dimensions if match.end() == len(data) and data[match.end() - 1] == 0xd9 else None
        if end == len(data):
            return None
        pos = end - 1
    return None
