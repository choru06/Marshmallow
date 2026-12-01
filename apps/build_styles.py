#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Generate Qt styles and nine-slice surfaces from the shared design tokens."""
import json
import math
from pathlib import Path
import struct
import zlib

APP_DIR = Path(__file__).resolve().parent
SOURCE_DIR = APP_DIR.parent / 'source'


def rgb(hex_color):
    return tuple(bytes.fromhex(hex_color.lstrip('#')))


def chunk(kind, data):
    return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))


def surface_png(face, ink, radius, elevation, pressed=False):
    """Draw the rounded face and downward shadow inside one transparent tile."""
    size = 56
    top, bottom = (3, size - 4) if pressed else (1, size - 6)
    half_width = (size - 6) / 2
    half_height = (bottom - top) / 2
    center_y = (top + bottom) / 2
    radius = min(radius, half_width, half_height)
    sigma = max(.7, elevation['blur'] / 2.5)

    def distance(x, y):
        dx = abs(x - size / 2) - half_width + radius
        dy = abs(y - center_y) - half_height + radius
        return math.hypot(max(dx, 0), max(dy, 0)) + min(max(dx, dy), 0) - radius

    rows = bytearray()
    for y in range(size):
        rows.append(0)  # PNG scanline filter
        for x in range(size):
            face_alpha = max(0, min(1, .5 - distance(x + .5, y + .5)))
            shadow_distance = distance(x + .5, y + .5 - elevation['y'])
            shadow_alpha = elevation['opacity'] * .5 * math.erfc(shadow_distance / (math.sqrt(2) * sigma))
            visible_shadow = (1 - face_alpha) * shadow_alpha
            alpha = face_alpha + visible_shadow
            rows.extend(round((a * face_alpha + b * visible_shadow) / alpha) if alpha else 0
                        for a, b in zip(face, ink))
            rows.append(round(255 * alpha))
    header = struct.pack('>2I5B', size, size, 8, 6, 0, 0, 0)
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header) + chunk(b'IDAT', zlib.compress(rows, 9)) + chunk(b'IEND', b'')


def main():
    palettes = json.loads((SOURCE_DIR / 'palettes.json').read_text())
    night = json.loads((SOURCE_DIR / 'dark-palettes.json').read_text())
    palettes.update({name + 'Dark': palette for name, palette in night.items()})
    design = json.loads((SOURCE_DIR / 'design.json').read_text())
    radius = design['geometry']['radius']
    template = (APP_DIR / 'Marshmallow.qss.in').read_text()
    styles = APP_DIR / 'styles'
    for flavour, palette in palettes.items():
        assets = styles / 'assets' / flavour
        assets.mkdir(parents=True, exist_ok=True)
        dark = flavour.endswith('Dark')
        shadow = rgb('#110E10' if dark else palette['ink'])
        for name, token, pressed in [('card', 'card', False), ('field', 'view', False),
                                     ('selected', 'tint', False), ('primary', 'accent', False),
                                     ('down', 'tint', True), ('primary-down', 'accent', True)]:
            elevation = design['elevation']['pressed' if pressed else 'rest']
            (assets / f'{name}.png').write_bytes(surface_png(rgb(palette[token]), shadow,
                                                              radius, elevation, pressed))
        css = template.replace('@assets', f'assets/{flavour}').replace('@radius', str(radius))
        if dark:
            css = ("QWidget { color: @ink; }\nQMainWindow, QDialog, QTabWidget::pane { background: @window; }\n"
                   "QAbstractItemView, QLineEdit, QPlainTextEdit, QTextEdit { background-color: @view; }\n" + css)
        for token, value in palette.items():
            css = css.replace('@' + token, value)
        (styles / f'{flavour}.qss').write_text(css)


if __name__ == '__main__':
    main()
