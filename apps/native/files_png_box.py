"""Bounded integer-bin area reduction for 8-bit PNG scanlines."""
from collections import OrderedDict
from operator import mul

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
