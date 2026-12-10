"""Bounded scanline sampler for large, non-interlaced 8-bit PNG previews."""
# SPDX-License-Identifier: MIT
# Paeth threshold formulation adapted from stb_image.h, 5c205738c191bcb0abc65c4febfa9bd25ff35234
# Upstream MIT alternative (source: https://github.com/nothings/stb):
# Copyright (c) 2017 Sean Barrett
# Permission is hereby granted, free of charge, to any person obtaining a copy of
# this software and associated documentation files (the "Software"), to deal in
# the Software without restriction, including without limitation the rights to
# use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies
# of the Software, and to permit persons to whom the Software is furnished to do
# so, subject to the following conditions:
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.
from math import gcd
from operator import itemgetter
import struct
import zlib

from .files_preview import IMAGE_LIMIT, MAX_PNG_EDGE, MAX_PREVIEW_EDGE
from .files_png_box import BoxSampler

SIGNATURE = b'\x89PNG\r\n\x1a\n'
CHANNELS = {0: 1, 2: 3, 4: 2, 6: 4}
# Average and Paeth have sequential byte dependencies. Bound Python work on
# difficult inputs rather than making the only preview worker unresponsive.
SLOW_FILTER_LIMIT = 32 * 1024 * 1024
BLOCK = 65536


def png_dimensions(data):
    if len(data) < 33 or not data.startswith(SIGNATURE + b'\x00\x00\x00\x0dIHDR'):
        raise ValueError('PNG header')
    return struct.unpack_from('>II', data, 16)


def _chunk(kind, payload):
    return (struct.pack('>I', len(payload)) + kind + payload
            + struct.pack('>I', zlib.crc32(payload, zlib.crc32(kind))))


def _nearest_row_sampler(width, out_w, bpp):
    """Compile the existing pixel-center gather once for this preview."""
    if width == out_w:
        return lambda row: row
    if out_w == 1:
        start = width // 2 * bpp
        return lambda row: row[start:start + bpp]
    if width % out_w == 0:
        scale = width // out_w
        start, step = scale // 2 * bpp, scale * bpp
        if bpp == 1:
            return lambda row: row[start::step]

        def regular(row):
            selected = bytearray(out_w * bpp)
            for c in range(bpp):
                selected[c::bpp] = row[start + c::step]
            return bytes(selected)

        return regular
    # Rational scales with a short repeating phase (e.g. 3840 -> 1024)
    # also have fixed strides within each phase. This is the same center
    # formula, split into residue classes, not a different sampling rule.
    common = gcd(width, out_w)
    period = out_w // common
    if period <= 16 and out_w >= 64:
        step = width // common * bpp
        offsets = tuple(((2 * x + 1) * width // (2 * out_w)) * bpp for x in range(period))
        target_step = period * bpp

        def periodic(row):
            selected = bytearray(out_w * bpp)
            for x, start in enumerate(offsets):
                for c in range(bpp):
                    selected[x * bpp + c::target_step] = row[start + c::step]
            return bytes(selected)

        return periodic
    # Irregular ratios use exactly the same indices. Gather byte values in
    # C rather than allocate a separate Python bytes slice for each pixel.
    xs = [((2 * x + 1) * width // (2 * out_w)) * bpp for x in range(out_w)]
    if out_w < 32:
        return lambda row: b''.join(row[x:x + bpp] for x in xs)
    gather = itemgetter(*(x + c for x in xs for c in range(bpp)))
    return lambda row: bytes(gather(row))


def stream_png_preview(data, max_edge=MAX_PREVIEW_EDGE, *, sampling='nearest', cancelled=None):
    """Return (PNG bytes, sampled width, sampled height, alpha-channel flag).

    Nearest preserves pixel-center samples; box averages bounded integer bins.
    Input stays compressed except for bounded blocks, scanlines and (for box)
    a bounded strip cache. No full-size raster is allocated.
    """
    if cancelled is not None and cancelled():
        raise ValueError('preview cancelled')
    if sampling not in ('nearest', 'box'):
        raise ValueError('invalid PNG sampling')
    width, height = png_dimensions(data)
    if (len(data) > IMAGE_LIMIT or not (1 <= width <= MAX_PNG_EDGE and 1 <= height <= MAX_PNG_EDGE)
            or type(max_edge) is not int or not 1 <= max_edge <= MAX_PREVIEW_EDGE):
        raise ValueError('image dimensions')
    depth, color, compression, filtering, interlace = struct.unpack_from('5B', data, 24)
    if depth != 8 or color not in CHANNELS or compression or filtering or interlace:
        raise ValueError('unsupported PNG layout')
    bpp = CHANNELS[color]
    row_size = width * bpp
    stride = row_size + 1
    longest = max(width, height)
    out_w = max(1, (width * min(longest, max_edge) + longest // 2) // longest)
    out_h = max(1, (height * min(longest, max_edge) + longest // 2) // longest)
    box = BoxSampler(width, height, out_w, out_h, bpp, color in (4, 6)) if sampling == 'box' else None
    nearest = _nearest_row_sampler(width, out_w, bpp) if box is None else None
    ys = [(2 * y + 1) * height // (2 * out_h) for y in range(out_h)] if box is None else ()
    low = int.from_bytes(b'\x7f' * row_size, 'little')
    high = int.from_bytes(b'\x80' * row_size, 'little')

    def add_bytes(a, b):
        # Parallel modulo-256 addition without carry between bytes.
        return ((a & low) + (b & low)) ^ ((a ^ b) & high)

    last_sub_raw = last_sub_row = None

    def sub_row(raw):
        # Sub depends only on the residual bytes, not the preceding row.
        # Retain one decoded scanline for repeated horizontal bands. The
        # zero-predecessor Paeth shortcut is mathematically the same filter.
        nonlocal last_sub_raw, last_sub_row
        if raw == last_sub_raw:
            return last_sub_row
        # Parallel prefix sums independently in each interleaved channel.
        value = int.from_bytes(raw, 'little')
        shift = bpp * 8
        while shift < row_size * 8:
            value = add_bytes(value, value << shift)
            shift *= 2
        last_sub_raw = raw
        last_sub_row = value.to_bytes(row_size, 'little')
        return last_sub_row

    previous = bytes(row_size)
    pending = b''
    rows = sampled = slow_work = 0
    decoder = zlib.decompressobj()
    encoder = zlib.compressobj(1)
    encoded = bytearray()

    def consume(block):
        nonlocal pending, previous, rows, sampled, slow_work
        if cancelled is not None and cancelled():
            raise ValueError('preview cancelled')
        pending += block
        offset = 0
        while len(pending) - offset >= stride:
            if rows >= height:
                raise ValueError('PNG excess scanlines')
            mode = pending[offset]
            raw = pending[offset + 1:offset + stride]
            offset += stride
            if mode == 0:
                row = raw
            elif mode == 1:
                row = sub_row(raw) if raw.count(0) != row_size else raw
            elif mode == 2:
                row = (add_bytes(int.from_bytes(raw, 'little'), int.from_bytes(previous, 'little'))
                       .to_bytes(row_size, 'little')) if raw.count(0) != row_size else previous
            elif mode == 4 and raw.count(0) == row_size:
                # Zero residual with Paeth reproduces the preceding row.
                row = previous
            elif mode == 4 and previous.count(0) == row_size:
                row = sub_row(raw)
            elif (mode == 4 and width > 1
                  and previous[:bpp] == previous[bpp:2 * bpp]
                  and previous == previous[:bpp] * width):
                # A uniform preceding row has b == c after the first pixel,
                # so Paeth is exactly Sub with an adjusted first pixel.
                first = bytes((a + b) & 255 for a, b in zip(raw[:bpp], previous[:bpp]))
                row = (first * width if raw.count(0, bpp) == row_size - bpp
                       else sub_row(first + raw[bpp:]))
            elif mode in (3, 4):
                slow_work += row_size
                if slow_work > SLOW_FILTER_LIMIT:
                    raise ValueError('PNG filter work limit')
                row = bytearray(raw)
                for i in range(bpp):
                    row[i] = (row[i] + (previous[i] // 2 if mode == 3 else previous[i])) & 255
                if mode == 3:
                    for i in range(bpp, row_size):
                        row[i] = (row[i] + (row[i - bpp] + previous[i]) // 2) & 255
                else:
                    for i in range(bpp, row_size):
                        a, b, c = row[i - bpp], previous[i], previous[i - bpp]
                        # Threshold formulation from stb_image (MIT option),
                        # 5c205738c191bcb0abc65c4febfa9bd25ff35234.
                        # Same predictor including PNG's tie order, fewer abs calls.
                        threshold = 3 * c - (a + b)
                        if a < b:
                            lo, hi = a, b
                        else:
                            lo, hi = b, a
                        predictor = hi if threshold <= lo else lo if hi <= threshold else c
                        row[i] = (row[i] + predictor) & 255
                row = bytes(row)
            else:
                raise ValueError('PNG filter')
            if box is not None:
                selected = box.push(row)
            elif sampled < out_h and rows == ys[sampled]:
                selected = nearest(row)
            else:
                selected = None
            if selected is not None:
                encoded.extend(encoder.compress(b'\0' + selected))
                sampled += 1
            previous = row
            rows += 1
        pending = pending[offset:]
        if rows == height and pending:
            raise ValueError('PNG excess scanline data')

    def feed(piece):
        if decoder.eof and len(piece):
            raise ValueError('PNG extra compressed data')
        while True:
            block = decoder.decompress(piece, BLOCK)
            if decoder.unused_data:
                raise ValueError('PNG extra compressed data')
            consume(block)
            piece = decoder.unconsumed_tail
            if not piece and (len(block) < BLOCK or decoder.eof):
                return

    metadata = []
    seen = set()
    pos, idat, idat_closed = 8, False, False
    view = memoryview(data)
    try:
        for _ in range(4096):
            if cancelled is not None and cancelled():
                raise ValueError('preview cancelled')
            if pos + 12 > len(data):
                raise ValueError('PNG truncated chunk')
            length, kind = struct.unpack_from('>I4s', data, pos)
            start, end = pos + 8, pos + 8 + length
            if end + 4 > len(data):
                raise ValueError('PNG chunk length')
            payload = view[start:end]
            crc, = struct.unpack_from('>I', data, end)
            if zlib.crc32(payload, zlib.crc32(kind)) != crc:
                raise ValueError('PNG CRC')
            if not all(65 <= c <= 90 or 97 <= c <= 122 for c in kind) or kind[2] & 32:
                raise ValueError('PNG chunk type')
            if kind == b'IHDR':
                if pos != 8 or length != 13:
                    raise ValueError('PNG IHDR')
            elif kind == b'IDAT':
                if idat_closed:
                    raise ValueError('PNG nonconsecutive IDAT')
                idat = True
                for i in range(0, length, BLOCK):
                    feed(payload[i:i + BLOCK])
            elif kind == b'IEND':
                if length or not idat or end + 4 != len(data) or not decoder.eof or pending or rows != height or sampled != out_h:
                    raise ValueError('PNG incomplete stream')
                encoded.extend(encoder.flush())
                header = struct.pack('>IIBBBBB', out_w, out_h, 8, color, 0, 0, 0)
                return (SIGNATURE + _chunk(b'IHDR', header) + b''.join(metadata)
                        + _chunk(b'IDAT', encoded) + _chunk(b'IEND', b''),
                        out_w, out_h, color in (4, 6))
            else:
                if idat:
                    idat_closed = True
                # Do not silently lose transparency, orientation, ICC profiles
                # or animation semantics. The normal Qt path still handles
                # these formats below its existing full-pixel limit.
                if kind in (b'tRNS', b'iCCP', b'eXIf', b'acTL', b'fcTL', b'fdAT',
                            b'cICP', b'mDCV', b'cLLI', b'sBIT') or not kind[0] & 32:
                    raise ValueError('unsupported PNG chunk')
                if kind in (b'gAMA', b'cHRM', b'sRGB'):
                    if idat or kind in seen or length != {b'gAMA': 4, b'cHRM': 32, b'sRGB': 1}[kind]:
                        raise ValueError('PNG color metadata')
                    if (kind == b'gAMA' and not any(payload)) or (kind == b'sRGB' and payload[0] > 3):
                        raise ValueError('PNG color metadata')
                    seen.add(kind)
                    metadata.append(_chunk(kind, bytes(payload)))
            pos = end + 4
        raise ValueError('PNG chunk limit')
    except zlib.error as error:
        raise ValueError('PNG compression') from error


def progressive_png_preview(data, max_edge=MAX_PREVIEW_EDGE, *, publish=None, cancelled=None):
    """Publish one fully validated fast image, then refine the same immutable input."""
    if publish is not None:
        fast = stream_png_preview(data, max_edge, sampling='nearest', cancelled=cancelled)
        if cancelled is not None and cancelled():
            raise ValueError('preview cancelled')
        publish(fast)
        del fast
    return stream_png_preview(data, max_edge, sampling='box', cancelled=cancelled)
