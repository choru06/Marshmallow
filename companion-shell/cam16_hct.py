# SPDX-License-Identifier: Apache-2.0
# Copyright 2021 Google LLC (CAM16 and color-space equations).
# Marshmallow contributors: Python adaptation with bounded binary gamut solver.
# Based on material-foundation/material-color-utilities, Apache-2.0.
# See colorize/LICENSE.txt and THIRD_PARTY.md for attribution.
"""CAM16 hue/chroma and CIE L* tone, with an sRGB-only gamut solver.

The viewing conditions match Material Color Utilities' default D65 surround.
Unlike its optimized boundary solver, this implementation uses bounded binary
searches in lightness and chroma. It preserves hue and L* when possible and
reduces chroma rather than clipping channels. No compiled dependency.
"""
import math

RGB_XYZ = ((.41233895, .35762064, .18051042),
           (.2126, .7152, .0722),
           (.01932141, .11916382, .95034478))
XYZ_RGB = ((3.2413774792388685, -1.5376652402851851, -.49885366846268053),
           (-.9691452513005321, 1.8758853451067872, .04156585616912061),
           (.05562093689691305, -.20395524564742123, 1.0571799111220335))
XYZ_CONE = ((.401288, .650173, -.051461),
            (-.250268, 1.204414, .045854),
            (-.002079, .048952, .953127))
CONE_XYZ = ((1.86206786, -1.01125463, .14918677),
            (.38752654, .62144744, -.00897398),
            (-.01584150, -.03412294, 1.04996444))
D65 = (95.047, 100., 108.883)
EPSILON = 216 / 24389
KAPPA = 24389 / 27


def mat(matrix, values):
    # All CAM16 matrices are 3x3. Keep sum() and the original term order
    # (including Python's version-specific float summation), without a
    # zip and generator for each row.
    x, y, z = values
    if type(matrix) is tuple and len(matrix) == 3:
        (a, b, c), (d, e, f), (g, h, i) = matrix
        return (sum((a * x, b * y, c * z)),
                sum((d * x, e * y, f * z)),
                sum((g * x, h * y, i * z)))
    return tuple(sum((a * x, b * y, c * z)) for a, b, c in matrix)


def _linear(channel):
    c = channel / 255
    return 100 * (c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4)


# Fixed sRGB byte domain; no unbounded cache or image-specific state.
_LINEAR_8BIT = tuple(_linear(channel) for channel in range(256))


def linear(channel):
    if type(channel) is int and 0 <= channel <= 255:
        return _LINEAR_8BIT[channel]
    return _linear(channel)


# Fixed sRGB byte domain. Precompute individual matrix products, not a
# combined matrix: preserve every multiplication and Python sum's term order.
_RGB_XYZ_TERMS = tuple(tuple(tuple(row[column] * value for row in RGB_XYZ)
                            for value in _LINEAR_8BIT) for column in range(3))


def _rgb_xyz(red, green, blue):
    if (type(red) is int and type(green) is int and type(blue) is int
            and 0 <= red <= 255 and 0 <= green <= 255 and 0 <= blue <= 255):
        r, g, b = _RGB_XYZ_TERMS
        rx, ry, rz = r[red]
        gx, gy, gz = g[green]
        bx, by, bz = b[blue]
        return sum((rx, gx, bx)), sum((ry, gy, by)), sum((rz, gz, bz))
    return mat(RGB_XYZ, (linear(red), linear(green), linear(blue)))


def delinear(channel):
    c = min(1., max(0., channel / 100))
    return round(255 * (12.92 * c if c <= .0031308 else 1.055 * c ** (1 / 2.4) - .055))


def y_from_tone(tone):
    return 100 * (((tone + 16) / 116) ** 3 if tone > 8 else tone / KAPPA)


def tone_from_y(y):
    normalized = max(0., y / 100)
    return 116 * normalized ** (1 / 3) - 16 if normalized > EPSILON else KAPPA * normalized


# Default viewing conditions: D65, L*=50, surround 2, adapted luminance.
_N = y_from_tone(50) / 100
_LA = 200 / math.pi * _N
_F = 1.
_C = .69
_Z = 1.48 + math.sqrt(_N)
_NBB = .725 / _N ** .2
_K4 = (1 / (5 * _LA + 1)) ** 4
_FL = _K4 * _LA + .1 * (1 - _K4) ** 2 * (5 * _LA) ** (1 / 3)
_D = max(0., min(1., 1 - math.exp((-_LA - 42) / 92) / 3.6))
_RGB_D = tuple(_D * 100 / value + 1 - _D for value in mat(XYZ_CONE, D65))
_ALPHA_SCALE = (1.64 - .29 ** _N) ** .73


def adapt(value):
    magnitude = (_FL * abs(value) / 100) ** .42
    return math.copysign(400 * magnitude / (magnitude + 27.13), value)


def unadapt(value):
    magnitude = min(399.999999, abs(value))
    return math.copysign(100 / _FL * (27.13 * magnitude / (400 - magnitude)) ** (1 / .42), value)


def adapted_xyz(xyz):
    r, g, b = mat(XYZ_CONE, xyz)
    dr, dg, db = _RGB_D
    return adapt(r * dr), adapt(g * dg), adapt(b * db)


_WHITE_A = adapted_xyz(D65)
_AW = (2 * _WHITE_A[0] + _WHITE_A[1] + .05 * _WHITE_A[2]) * _NBB


def hct_from_rgb(rgb):
    """Return hue degrees, CAM16 chroma, and L* tone."""
    red, green, blue = rgb
    xyz = _rgb_xyz(red, green, blue)
    r, g, b = adapted_xyz(xyz)
    opponent_a = (11 * r - 12 * g + b) / 11
    opponent_b = (r + g - 2 * b) / 9
    hue = math.degrees(math.atan2(opponent_b, opponent_a)) % 360
    achromatic = (2 * r + g + .05 * b) * _NBB
    j = 100 * max(0., achromatic / _AW) ** (_C * _Z)
    eccentricity = .25 * (math.cos(math.radians(hue) + 2) + 3.8)
    p1 = 50000 / 13 * eccentricity * _NBB
    t = max(0., p1 * math.hypot(opponent_a, opponent_b) / max(.000001, r + g + 1.05 * b + .305))
    chroma = t ** .9 * _ALPHA_SCALE * math.sqrt(j / 100)
    return hue, chroma, tone_from_y(xyz[1])


def _hue_terms(hue):
    radians = math.radians(hue)
    sine, cosine = math.sin(radians), math.cos(radians)
    p1 = .25 * (math.cos(radians + 2) + 3.8) * 50000 / 13 * _NBB
    return sine, cosine, 23 * p1, 11 * cosine + 108 * sine


def xyz_from_jch(j, chroma, hue):
    """Inverse CAM16 under the same fixed conditions."""
    if j <= 0:
        return (0., 0., 0.)
    return _xyz_from_jch(j, chroma, _hue_terms(hue))


def _xyz_from_jch(j, chroma, terms):
    sine, cosine, base, direction = terms
    t = (chroma / math.sqrt(j / 100) / _ALPHA_SCALE) ** (1 / .9)
    ac = _AW * (j / 100) ** (1 / (_C * _Z))
    p2 = ac / _NBB
    denominator = base + t * direction
    if abs(denominator) < 1e-12:
        raise ValueError("Degenerate CAM16 response")
    gamma = 23 * (p2 + .305) * t / denominator
    a, b = gamma * cosine, gamma * sine
    responses = ((460 * p2 + 451 * a + 288 * b) / 1403,
                 (460 * p2 - 891 * a - 261 * b) / 1403,
                 (460 * p2 - 220 * a - 6300 * b) / 1403)
    r, g, b = responses
    dr, dg, db = _RGB_D
    cones = unadapt(r) / dr, unadapt(g) / dg, unadapt(b) / db
    return mat(CONE_XYZ, cones)


def rgb_at_tone(hue, chroma, tone):
    # Fixed target Y. Newton's method with a conservative starting point,
    # followed by a residual and gamut check; no out-of-gamut clipping.
    target = y_from_tone(tone)
    j = min(100., max(.001, math.sqrt(target) * 11))
    try:
        return _rgb_at_tone(chroma, target, j, _hue_terms(hue))
    except (OverflowError, ZeroDivisionError, ValueError):
        return None


def _rgb_at_tone(chroma, target, j, terms):
    try:
        for _ in range(12):
            xyz = _xyz_from_jch(j, chroma, terms)
            current = xyz[1]
            if current <= 0 or not math.isfinite(current):
                return None
            if abs(current - target) < .0005:
                break
            next_j = j - (current - target) * j / (2 * current)
            if not 0 < next_j <= 100.1:
                return None
            j = next_j
        else:
            # Only an exhausted loop advanced j since the last observation.
            # On convergence, the already computed XYZ is exactly the same.
            xyz = _xyz_from_jch(j, chroma, terms)
        rgb = mat(XYZ_RGB, xyz)
        if abs(xyz[1] - target) > .005 or any(not -.001 <= value <= 100.001 for value in rgb):
            return None
        return delinear(rgb[0]), delinear(rgb[1]), delinear(rgb[2])
    except (OverflowError, ZeroDivisionError, ValueError):
        return None


def solve_hct(hue, chroma, tone):
    """Choose the requested HCT or a lower-chroma in-gamut color."""
    if not all(math.isfinite(value) for value in (hue, chroma, tone)):
        raise ValueError("Nonfinite HCT")
    hue %= 360
    chroma = min(150., max(0., chroma))
    tone = min(100., max(0., tone))
    target = y_from_tone(tone)
    grey = delinear(target)
    if chroma < .001 or tone < .001 or tone > 99.999:
        return (grey, grey, grey)
    # All gamut probes share hue, target Y and the initial Newton seed.
    terms = _hue_terms(hue)
    j = min(100., max(.001, math.sqrt(target) * 11))
    exact = _rgb_at_tone(chroma, target, j, terms)
    if exact is not None:
        return exact
    low, high = 0., chroma
    best = (grey, grey, grey)
    for _ in range(17):
        candidate = (low + high) / 2
        rgb = _rgb_at_tone(candidate, target, j, terms)
        if rgb is None:
            high = candidate
        else:
            low, best = candidate, rgb
    return best
