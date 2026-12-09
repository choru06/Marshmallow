"""Bounded integer-bin area reduction for 8-bit PNG scanlines."""
from array import array
from collections import OrderedDict
from operator import mul
from sys import byteorder

STRIP_CACHE_LIMIT = 4


def _weighted_sum_fallback(samples, alphas):
    return sum(map(mul, samples, alphas))


try:
    # Python 3.12+ provides an exact integer dot product in C.
    from math import sumprod as _weighted_sum
except ImportError:  # Keep older Python runtimes supported.
    _weighted_sum = _weighted_sum_fallback


def _bin_planes(rows, bins, bin_width, channels):
    """Gather an equal-width strip into contiguous per-bin channel samples."""
    count = bin_width * len(rows)
    stride = bin_width * channels
    planes = []
    for c in range(channels):
        plane = bytearray(bins * count)
        for y, row in enumerate(rows):
            for x in range(bin_width):
                plane[y * bin_width + x::count] = row[c + x * channels::stride]
        planes.append(bytes(plane))
    return planes


def _uniform_alpha(rows, channels):
    alpha = rows[0][channels - 1]
    return all(row[channels - 1::channels].count(alpha) == len(row) // channels for row in rows)


def _reduce_uniform_strip(rows, bins, bin_width, channels):
    """Sum equal bins in independent integer lanes, with exact rounding."""
    count = bin_width * len(rows)
    width = bins * bin_width * channels
    power_of_two = count & (count - 1) == 0
    lane = 2 if power_of_two else 4
    scratch = bytearray(width * lane)
    vertical = 0
    for row in rows:
        scratch[::lane] = row
        vertical += int.from_bytes(scratch, 'little')
    step = channels * lane * 8
    horizontal = vertical
    span = 1
    # Reuse overlapping partial sums: 8-wide bins need three shifts.
    while span * 2 <= bin_width:
        horizontal += horizontal >> (span * step)
        span *= 2
    for x in range(span, bin_width):
        horizontal += vertical >> (x * step)
    # At most 8*16 samples, so every rounded sum is <= 32704.
    # Power-of-two counts fit 16-bit lanes. The shifted adjacent lane
    # cannot reach the low byte, because the shift is at most seven bits.
    half = bytes((count // 2,)) + bytes(lane - 1)
    rounded = horizontal + int.from_bytes(half * width, 'little')
    if power_of_two:
        packed = (rounded >> (count.bit_length() - 1)).to_bytes(width * lane, 'little')
        byte = 0
    else:
        # ceil(2**24/count) overestimates the quotient by strictly less
        # than 32704/2**24 < 1/128 <= 1/count; no integer boundary crosses.
        # The rounded quotient is <=255, so the product fits each 32-bit lane.
        reciprocal = ((1 << 24) + count - 1) // count
        packed = (rounded * reciprocal).to_bytes(width * lane, 'little')
        byte = 3
    result = bytearray(bins * channels)
    for c in range(channels):
        result[c::channels] = packed[c * lane + byte::bin_width * channels * lane]
    return bytes(result)


def _reduce_binary_strip(rows, bins, bin_width, channels):
    """Exact box reduction when every alpha sample is 0 or 255.

    Mask out hidden colors in 16-bit lanes; division by the opaque sample
    count is identical to weighting by 255. A fully transparent bin still
    averages its original hidden colors, as in the scalar path.
    """
    alphas = []
    for row in rows:
        values = row[channels - 1::channels]
        if values.count(0) + values.count(255) != len(values):
            return None
        alphas.append(values)
    count = bin_width * len(rows)
    width = bins * bin_width * channels
    step = channels * 16
    raw = bytearray(width * 2)
    mask = bytearray(width * 2)
    unweighted = weighted = 0
    for row, values in zip(rows, alphas):
        raw[::2] = row
        samples = int.from_bytes(raw, 'little')
        unweighted += samples
        # Repeat each binary alpha across the corresponding sample lanes.
        for c in range(channels):
            mask[c * 2::channels * 2] = values
        weighted += samples & int.from_bytes(mask, 'little')

    def reduce_lanes(vertical):
        horizontal = vertical
        span = 1
        while span * 2 <= bin_width:
            horizontal += horizontal >> (span * step)
            span *= 2
        for x in range(span, bin_width):
            horizontal += vertical >> (x * step)
        # 8*16*255 <= 32640: no carry can reach a neighboring lane.
        values = array('H')
        values.frombytes(horizontal.to_bytes(width * 2, 'little'))
        if byteorder != 'little':
            values.byteswap()
        return values

    visible = reduce_lanes(weighted)
    hidden = None
    result = bytearray(bins * channels)
    for i in range(bins):
        base = i * channels
        start = i * bin_width * channels
        alpha_sum = visible[start + channels - 1]
        result[base + channels - 1] = (alpha_sum + count // 2) // count
        if alpha_sum:
            values, divisor = visible, alpha_sum // 255
        else:
            if hidden is None:
                hidden = reduce_lanes(unweighted)
            values, divisor = hidden, count
        for c in range(channels - 1):
            result[base + c] = (values[start + c] + divisor // 2) // divisor
    return bytes(result)


class BoxSampler:
    """Collect one output row's input rows, never the whole raster.

    Noninteger scale factors use adjacent integer bins, not fractional-area
    weights. Alpha-bearing color is averaged in premultiplied form, then
    converted back to straight samples. Fully transparent bins retain the
    mean hidden color. All averaging is in stored sample space, not linear light.
    """

    def __init__(self, width, height, out_width, out_height, channels, alpha):
        if not (1 <= out_width <= width <= 8192 and 1 <= out_height <= height <= 8192
                and channels in (1, 2, 3, 4) and alpha == (channels in (2, 4))
                and out_width <= 1024 and out_height <= 1024):
            raise ValueError('invalid box geometry')
        self.width = width
        self.height = height
        self.out_width = out_width
        self.out_height = out_height
        self.channels = channels
        self.alpha = alpha
        self.x_edges = [x * width // out_width * channels for x in range(out_width + 1)]
        self.y_edges = [y * height // out_height for y in range(out_height + 1)]
        # The streaming preview's aspect-fit geometry needs at most 12 rows.
        # Keep this limit explicit so a different caller cannot allocate an image.
        if max(b - a for a, b in zip(self.y_edges, self.y_edges[1:])) > 16:
            raise ValueError('box strip limit')
        self.rows = []
        self.input_y = 0
        self.output_y = 0
        self.cache = OrderedDict()

    def push(self, row):
        if len(row) != self.width * self.channels or self.input_y >= self.height:
            raise ValueError('invalid box row')
        self.rows.append(row)
        self.input_y += 1
        if self.input_y < self.y_edges[self.output_y + 1]:
            return None
        strip = tuple(self.rows)
        self.rows.clear()
        self.output_y += 1
        if strip in self.cache:
            self.cache.move_to_end(strip)
            return self.cache[strip]
        # Repeated rows carry identical weight and need only be averaged once.
        effective = strip[:1] if all(row == strip[0] for row in strip[1:]) else strip
        result = self._reduce(effective)
        self.cache[strip] = result
        if len(self.cache) > STRIP_CACHE_LIMIT:
            self.cache.popitem(last=False)
        return result

    def _reduce(self, rows):
        bpp = self.channels
        first = rows[0][:bpp]
        uniform = first * self.width
        if all(row == uniform for row in rows):
            return first * self.out_width
        if len(rows) == 1 and self.width == self.out_width:
            return rows[0]
        # For equal-width bins, a repeated horizontal tile produces identical
        # output bins. Verify exact equality across every row before reuse.
        period = self.out_width
        if period >= 8 and self.width % period == 0:
            bin_bytes = self.x_edges[1]
            first_row = rows[0]
            for candidate in (1, 2, 4, 8, 16, 32, 64):
                if candidate * 2 > period or period % candidate:
                    continue
                size = candidate * bin_bytes
                copies = period // candidate
                # Reject most nonperiodic rows without allocating a full row.
                if first_row[:size] != first_row[size:2 * size]:
                    continue
                if all(row == row[:size] * copies for row in rows):
                    period = candidate
                    break
        # Large, equal-width strips benefit from moving the row gather out
        # of the per-pixel loop. Restrict the transpose to common 1–8x bins;
        # small/repeated/fractional bins keep the original allocation pattern.
        planes = None
        if (period >= 256 and len(rows) > 1 and self.width % period == 0
                and self.width // period <= 8):
            bin_width = self.width // period
            if not self.alpha or _uniform_alpha(rows, bpp):
                return _reduce_uniform_strip(rows, period, bin_width, bpp)
            binary = _reduce_binary_strip(rows, period, bin_width, bpp)
            if binary is not None:
                return binary
            count = bin_width * len(rows)
            planes = _bin_planes(rows, period, bin_width, bpp)
        result = bytearray(period * bpp)
        for i in range(period):
            if planes is None:
                start, end = self.x_edges[i], self.x_edges[i + 1]
                pixels = rows[0][start:end] if len(rows) == 1 else b''.join(row[start:end] for row in rows)
                count = len(pixels) // bpp
            else:
                start, end = i * count, (i + 1) * count
            base = i * bpp
            alpha_sum = 0
            if self.alpha:
                alphas = pixels[bpp - 1::bpp] if planes is None else planes[-1][start:end]
                alpha_sum = sum(alphas)
                result[base + bpp - 1] = (alpha_sum + count // 2) // count
                # Constant alpha cancels from the weighted average; also retain
                # hidden color if every alpha sample is zero.
                weighted = 0 < alpha_sum < count * 255 and alphas.count(alphas[0]) != count
            else:
                weighted = False
            for c in range(bpp - int(self.alpha)):
                samples = pixels[c::bpp] if planes is None else planes[c][start:end]
                if weighted:
                    result[base + c] = (_weighted_sum(samples, alphas) + alpha_sum // 2) // alpha_sum
                else:
                    result[base + c] = (sum(samples) + count // 2) // count
        return bytes(result) * (self.out_width // period)
