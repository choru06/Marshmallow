"""Bounded prefix decompression for saved BLEND thumbnails (Linux)."""
import ctypes
import zlib
from contextlib import closing

from .files_blend_preview import MAX_PREFIX, extract_thumbnail, parse_header

CHUNK = 64 * 1024
MAX_COMPRESSED = 16 * 1024 * 1024
MAX_STEPS = 4096
HEADER_INPUT_LIMIT = 256 * 1024
ZSTD_WINDOW_LOG = 24  # 16 MiB maximum frame window.
ZSTD_MAGIC = b'\x28\xb5\x2f\xfd'
GZIP_MAGIC = b'\x1f\x8b'


class _Input:
    def __init__(self, read_at, size, check_cancel=None):
        self.read_at = read_at
        self.limit = min(size, MAX_COMPRESSED)
        self.offset = 0
        self.check_cancel = check_cancel

    def take(self):
        count = min(CHUNK, self.limit - self.offset)
        if count <= 0:
            return b''
        data = self.read_at(self.offset, count)
        if len(data) != count:
            raise ValueError('truncated compressed blend')
        self.offset += count
        return data


def _gzip_chunks(source):
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    pending = b''
    for _ in range(MAX_STEPS):
        if source.check_cancel is not None:
            source.check_cancel()
        if decoder.eof:
            decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
        if not pending:
            pending = source.take()
        try:
            output = decoder.decompress(pending, CHUNK)
        except zlib.error as error:
            raise ValueError('invalid gzip stream') from error
        tail = decoder.unused_data if decoder.eof else decoder.unconsumed_tail
        if not output and len(tail) == len(pending):
            raise ValueError('gzip prefix unavailable')
        pending = tail
        if output:
            yield output
    raise ValueError('gzip step limit')


class _Buffer(ctypes.Structure):
    _fields_ = [('data', ctypes.c_void_p), ('size', ctypes.c_size_t), ('pos', ctypes.c_size_t)]


def _zstd_library():
    try:
        lib = ctypes.CDLL('libzstd.so.1')
        lib.ZSTD_createDCtx.argtypes = []
        lib.ZSTD_createDCtx.restype = ctypes.c_void_p
        lib.ZSTD_freeDCtx.argtypes = [ctypes.c_void_p]
        lib.ZSTD_freeDCtx.restype = ctypes.c_size_t
        lib.ZSTD_DCtx_setParameter.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
        lib.ZSTD_DCtx_setParameter.restype = ctypes.c_size_t
        lib.ZSTD_decompressStream.argtypes = [ctypes.c_void_p, ctypes.POINTER(_Buffer), ctypes.POINTER(_Buffer)]
        lib.ZSTD_decompressStream.restype = ctypes.c_size_t
        lib.ZSTD_isError.argtypes = [ctypes.c_size_t]
        lib.ZSTD_isError.restype = ctypes.c_uint
    except (OSError, AttributeError) as error:
        raise ValueError('zstd decoder unavailable') from error
    return lib


def _zstd_chunks(source):
    lib = _zstd_library()
    ctx = lib.ZSTD_createDCtx()
    if not ctx:
        raise ValueError('zstd context unavailable')
    try:
        # ZSTD_d_windowLogMax = 100, stable public streaming API.
        if lib.ZSTD_isError(lib.ZSTD_DCtx_setParameter(ctx, 100, ZSTD_WINDOW_LOG)):
            raise ValueError('zstd window limit unavailable')
        # Zstandard advances pos in the supplied input buffer. Retain its
        # allocation until consumed, even if many output chunks are needed.
        raw = None
        src = _Buffer(None, 0, 0)
        output = ctypes.create_string_buffer(CHUNK)
        dst = _Buffer(ctypes.addressof(output), CHUNK, 0)
        for _ in range(MAX_STEPS):
            if source.check_cancel is not None:
                source.check_cancel()
            if src.pos == src.size:
                pending = source.take()
                raw = ctypes.create_string_buffer(pending)
                src = _Buffer(ctypes.addressof(raw), len(pending), 0)
            before = src.pos
            dst.pos = 0
            status = lib.ZSTD_decompressStream(ctx, ctypes.byref(dst), ctypes.byref(src))
            if lib.ZSTD_isError(status):
                raise ValueError('invalid or oversized zstd frame')
            if src.pos == before and not dst.pos:
                raise ValueError('zstd prefix unavailable')
            if dst.pos:
                yield ctypes.string_at(output, dst.pos)
    finally:
        lib.ZSTD_freeDCtx(ctx)
    raise ValueError('zstd step limit')


def _compressed_chunks(magic, source):
    if magic.startswith(GZIP_MAGIC):
        return _gzip_chunks(source), 'gzip'
    if magic == ZSTD_MAGIC:
        return _zstd_chunks(source), 'zstd'
    return None, None


def validate_compressed_blend(read_at, size, magic):
    """Validate the decoded header, not the scene or saved thumbnail."""
    chunks, _ = _compressed_chunks(magic, _Input(read_at, min(size, HEADER_INPUT_LIMIT)))
    if chunks is None:
        raise ValueError('unsupported document prefix')
    with closing(chunks):
        prefix = bytearray()

        def read(offset, count):
            end = offset + count
            if offset < 0 or count < 0 or end > 17:
                raise ValueError('blend header limit')
            while len(prefix) < end:
                try:
                    chunk = next(chunks)
                except StopIteration as error:
                    raise ValueError('truncated compressed blend') from error
                prefix.extend(chunk[:17 - len(prefix)])
            return bytes(prefix[offset:end])

        parse_header(read)


def read_blend_thumbnail(read_at, size, *, check_cancel=None, raw_above=None):
    """Decode only the bounded prefix needed by the existing thumbnail parser."""
    magic = read_at(0, min(4, size))
    chunks, compression = _compressed_chunks(magic, _Input(read_at, size, check_cancel))
    if chunks is None:
        return extract_thumbnail(read_at, size, check_cancel=check_cancel, raw_above=raw_above)
    with closing(chunks):
        # extract_thumbnail reads strictly forward, skipping REND payloads.
        # Retain only the current decompressed chunk and requested bytes.
        position = cursor = 0
        chunk = b''

        def decoded(offset, count):
            nonlocal position, cursor, chunk
            end = offset + count
            if offset < position or count < 0 or end > MAX_PREFIX:
                raise ValueError('decoded prefix limit')
            result = bytearray()
            while position < end:
                if cursor == len(chunk):
                    try:
                        chunk = next(chunks)
                    except StopIteration as error:
                        raise ValueError('truncated compressed blend') from error
                    cursor = 0
                take = min(len(chunk) - cursor, end - position)
                start = max(0, offset - position)
                if start < take:
                    result.extend(memoryview(chunk)[cursor + start:cursor + take])
                cursor += take
                position += take
            return bytes(result)

        result = extract_thumbnail(decoded, MAX_PREFIX, check_cancel=check_cancel, raw_above=raw_above)
        result['blendCompression'] = compression
        return result
