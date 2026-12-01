"""Rebuild the Marshmallow Touch Aurorae v2 SVGs, layout and theme metadata."""

import argparse
import json
import math
from pathlib import Path
import xml.etree.ElementTree as ET

from rounded_geometry import round_corner


ROOT = Path(__file__).resolve().parents[1]
THEME = "MarshmallowTouch"
DEFAULT_OUTPUT = ROOT / "data" / "aurorae" / "themes"
DESIGN = json.loads((ROOT / "source/design.json").read_text(encoding="utf-8"))
PALETTES = json.loads((ROOT / "source/palettes.json").read_text(encoding="utf-8"))
DARK_PALETTES = json.loads((ROOT / "source/dark-palettes.json").read_text(encoding="utf-8"))
PALETTES.update({flavor + "Dark": palette for flavor, palette in DARK_PALETTES.items()})

# The outer margins also delimit the KDecoration3 shadow texture. Aurorae
# removes these pixels from the window geometry and drops them when maximized.
PANEL_DEPTH = DESIGN["elevation"]["panel"]
SIDE_PADDING = PANEL_DEPTH["blur"]
SHADOW_OFFSET = PANEL_DEPTH["y"]
# Aurorae subtracts one pixel at each mask edge. Keep a clear top area so
# its mask can still use nonnegative coordinates with a downward-only shadow.
TOP_PADDING = 5
BOTTOM_PADDING = SIDE_PADDING + SHADOW_OFFSET + 1
SHADOW_REACH = 12
SHADOW_SIGMA = 4.4
SHADOW_COLOR = "#5e3b47"
NIGHT_SHADOW_COLOR = "#0b080a"
FRAME_RADIUS = DESIGN["geometry"]["radius"]
TILE_SIDE = SIDE_PADDING + FRAME_RADIUS
TILE_TOP = TOP_PADDING + SHADOW_OFFSET + FRAME_RADIUS
TILE_BOTTOM = BOTTOM_PADDING + FRAME_RADIUS
TILE_CENTER = 32
FRAME_WIDTH = 2 * TILE_SIDE + TILE_CENTER
FRAME_HEIGHT = TILE_TOP + TILE_CENTER + TILE_BOTTOM
BUTTON_SIZE = DESIGN["geometry"]["minimumTarget"]
BUTTON_FACE_RADIUS = min(FRAME_RADIUS, BUTTON_SIZE / 2)

GLYPHS = {
    "close": '<path d="m18 18 12 12m0-12L18 30"/>',
    "minimize": '<path d="M17 28.5h14"/>',
    "maximize": '<rect x="17" y="17" width="14" height="14" rx="3"/>',
    "restore": '<path d="M21.5 17v-.5a2 2 0 0 1 2-2H31a2 2 0 0 1 2 2v7.5a2 2 0 0 1-2 2h-.5"/><rect x="15" y="20" width="13" height="13" rx="2.5"/>',
    "menu": '<path d="M16 21c0-2 1.7-3.5 3.5-3.5h9c2 0 3.5 1.5 3.5 3.5v6c0 2-1.5 3.5-3.5 3.5h-9c-1.8 0-3.5-1.5-3.5-3.5zM16.5 22h15"/>',
    "appmenu": '<path d="M17 18.5h14M17 24h14M17 29.5h14"/>',
    "alldesktops": '<path d="m23 16 9 8-3.5.5-3.5 4-2-1.5-5.5 6 .5-1.5 4-5.5-2.5-2.5 4-4z"/>',
    "keepabove": '<path d="m17.5 26 6.5-6 6.5 6m-13-9h13"/>',
    "keepbelow": '<path d="m17.5 22 6.5 6 6.5-6m-13 9h13"/>',
    "shade": '<path d="M17 18h14m-13 11 6-6 6 6"/>',
    "help": '<path d="M18.5 20a5.5 5.5 0 0 1 11 .5c0 3.5-5.5 4-5.5 7"/><circle cx="24" cy="32" r=".55"/>',
}
STATES = ("active", "inactive", "hover", "hover-inactive", "pressed",
          "pressed-inactive", "deactivated", "deactivated-inactive")


def element(parent, tag, **attributes):
    attrs = {key.replace("_", "-"): str(value) for key, value in attributes.items()}
    return ET.SubElement(parent, tag, attrs)


def svg(width, height):
    root = ET.Element("svg", xmlns="http://www.w3.org/2000/svg", width=str(width),
                      height=str(height), viewBox=f"0 0 {width} {height}")
    root.append(ET.Comment(" SPDX-License-Identifier: MIT "))
    return root


def save_svg(path, root):
    ET.indent(root, space="  ")
    path.write_text(ET.tostring(root, encoding="unicode") + "\n", encoding="utf-8")


def rect(parent, x, y, width, height, **attributes):
    return element(parent, "rect", x=x, y=y, width=width, height=height, **attributes)


def shadow_contours(intensity):
    """Build nested quartic contours with the Gaussian opacity of each level."""
    previous = 0
    for half_step in range(2 * SHADOW_REACH, -2 * SHADOW_REACH - 1, -1):
        spread = half_step / 2
        coverage = 0.5 * math.erfc((spread - .25) / (SHADOW_SIGMA * math.sqrt(2)))
        target = round(255 * intensity * coverage)
        if target > previous:
            # Composite this layer over wider, fainter ones so the resulting
            # alpha is target/255. Levels too faint to change an 8-bit pixel vanish.
            yield spread, (target - previous) / (255 - previous)
            previous = target


def paint_slice(group, row, col, width, height, left, top, radius, *, radius_y=None, **paint):
    if row != 1 and col != 1:
        ry = radius if radius_y is None else radius_y
        shape = (f"M {left},{height} V {top + ry} {round_corner(radius, ry)} "
                 f"H {width} V {height} Z")
        element(group, "path", d=shape, **paint)
    else:
        x = left if col != 1 else 0
        y = top if row != 1 else 0
        rect(group, x, y, width - x, height - y, **paint)


def frame(root, prefix, origin_x, color, *, shadow=0, shadow_color=SHADOW_COLOR, mask_inset=0):
    # Aurorae sizes its blur FrameSvg two pixels smaller, then translates it
    # inward by one pixel. Removing one clear pixel per side in the mask tiles
    # puts its final quartic boundary exactly on the visible frame.
    widths = (TILE_SIDE - mask_inset, TILE_CENTER, TILE_SIDE - mask_inset)
    heights = (TILE_TOP - mask_inset, TILE_CENTER, TILE_BOTTOM - mask_inset)
    names = (("topleft", "top", "topright"), ("left", "center", "right"),
             ("bottomleft", "bottom", "bottomright"))
    contours = tuple(shadow_contours(shadow))
    for row, height in enumerate(heights):
        for col, width in enumerate(widths):
            x = origin_x + sum(widths[:col]) + (width if col == 2 else 0)
            y = sum(heights[:row]) + (height if row == 2 else 0)
            sx, sy = (-1 if col == 2 else 1), (-1 if row == 2 else 1)
            g = element(root, "g", id=f"{prefix}-{names[row][col]}",
                        transform=f"translate({x} {y}) scale({sx} {sy})")
            # Include the clear margins in the intrinsic bounds reported to KSvg.
            rect(g, 0, 0, width, height, fill="#000", fill_opacity="0")
            left = SIDE_PADDING - mask_inset
            top = (TOP_PADDING, 0, BOTTOM_PADDING)[row] - mask_inset
            if (row, col) != (1, 1) and contours:
                layers = element(g, "g", fill=shadow_color)
                for spread, opacity in contours:
                    # Translate the casting shape down once, then expand or
                    # contract each contour on the same quartic metric.
                    dy = min(spread, SHADOW_OFFSET) if row == 0 else spread
                    # Cap top expansion at the face tangent. Contract the
                    # vertical corner radius equally so its lower end stays
                    # inside the tile and KSvg preserves the full slice bounds.
                    shadow_top = top + sy * SHADOW_OFFSET - dy
                    paint_slice(layers, row, col, width, height, left - spread,
                                shadow_top, FRAME_RADIUS + spread,
                                radius_y=FRAME_RADIUS + dy, fill_opacity=f"{opacity:.6f}")
            paint_slice(g, row, col, width, height, left, top, FRAME_RADIUS, fill=color)


def decoration(palette, dark):
    stride = FRAME_WIDTH + 8
    width = 3 * stride
    root = svg(width, FRAME_HEIGHT + TILE_CENTER + 12)
    # Window shadows cover a larger surface and need more density than a panel.
    # Scale both active/inactive densities with the shared panel opacity.
    factors = (2.285714, 1.428571) if dark else (1.392857, .871429)
    window_depth = tuple(PANEL_DEPTH["opacity"] * factor for factor in factors)
    shade = NIGHT_SHADOW_COLOR if dark else SHADOW_COLOR
    for index, (state, role) in enumerate((("", "card"), ("-inactive", "window"))):
        origin_x = index * stride
        frame(root, "decoration" + state, origin_x, palette[role],
              shadow=window_depth[index], shadow_color=shade)
        # Aurorae uses NoBorder here. The opaque center reaches all four corners.
        rect(root, origin_x, FRAME_HEIGHT + 6, TILE_CENTER, TILE_CENTER,
             id=f"decoration-maximized{state}-center", fill=palette[role])
    frame(root, "mask", 2 * stride, "#000", mask_inset=1)
    rect(root, width - 2, FRAME_HEIGHT + 2, 1, 1, id="hint-stretch-borders")
    return root


def rgb(color):
    return tuple(int(color[p:p + 2], 16) for p in (1, 3, 5))


def mix(first, second, amount):
    return "#" + "".join(f"{round(a + (b - a) * amount):02x}"
                         for a, b in zip(rgb(first), rgb(second)))


def button_face(group, color, state, inactive, dark):
    # A true circle shares the glyph center. Keep the 48px square hit target.
    depth = DESIGN["elevation"]["pressed" if state == "pressed" else "rest"]
    strength = depth["opacity"] * (.70 if inactive else 1)
    shade = NIGHT_SHADOW_COLOR if dark else SHADOW_COLOR
    if state == "deactivated":
        strength *= .55
    for extent, weight in ((.6, .08), (.4, .14), (.2, .22), (0, .31), (-.2, .25)):
        # Each circular layer starts at or below the top of its face.
        spread = min(round(extent * depth["blur"], 2), depth["y"])
        element(group, "circle", cx=24, cy=24 + depth["y"], r=BUTTON_FACE_RADIUS + spread,
                fill=shade, fill_opacity=f"{strength * weight:.4f}")
    element(group, "circle", cx=24, cy=24, r=BUTTON_FACE_RADIUS, fill=color)


def button_colors(palette, is_close, state, inactive, dark):
    ink = palette["muted"] if inactive else palette["ink"]
    if dark:
        if is_close:
            # Keep the destructive control rose in every flavor; its pressed
            # state uses a dark glyph against a warm, lighter face.
            face = {"hover": "#82485a", "pressed": "#e19baa",
                    "deactivated": palette["window"]}.get(
                        state, mix(palette["card"], "#713b4b", .73))
            if state == "pressed":
                ink = "#351e26"
        else:
            face = {"hover": palette["tint"], "pressed": palette["accent"],
                    "deactivated": palette["window"]}.get(
                        state, mix(palette["card"], palette["tint"], .33))
            if state == "pressed":
                ink = palette["view"]
        if inactive and state != "pressed":
            face = mix(face, palette["window"], .28)
        if state == "deactivated":
            ink = mix(palette["muted"], palette["window"], .24)
        return face, ink
    if is_close:
        face = {"hover": "#efbfc7", "pressed": "#a24e65",
                "deactivated": "#f3eae7"}.get(state, "#f6dce0")
        if state == "pressed":
            ink = "#fffaf5"
    else:
        face = {"hover": mix(palette["view"], palette["tint"], .66),
                "pressed": mix(palette["tint"], palette["accent"], .19),
                "deactivated": palette["window"]}.get(state, palette["view"])
    if inactive and state != "pressed":
        face = mix(face, palette["window"], .32)
    if state == "deactivated":
        ink = mix(palette["muted"], palette["window"], .42)
    return face, ink


def button(name, glyph, palette, dark):
    stride = BUTTON_SIZE + 2
    root = svg(4 * stride, 2 * stride)
    is_close = name == "close"
    for index, state in enumerate(STATES):
        group = element(root, "g", id=f"{state}-center",
                        transform=f"translate({index % 4 * stride} {index // 4 * stride})")
        rect(group, 0, 0, BUTTON_SIZE, BUTTON_SIZE, fill="#fff", fill_opacity="0")
        base_state = state.split("-")[0]
        inactive = "inactive" in state
        face, ink = button_colors(palette, is_close, base_state, inactive, dark)
        # The artwork has a 48px design grid; center it inside the touch target.
        if BUTTON_SIZE != 48:
            inset = (BUTTON_SIZE - 48) / 2
            group = element(group, "g", transform=f"translate({inset} {inset})")
        button_face(group, face, base_state, inactive, dark)
        symbol = element(group, "g", fill="none", stroke=ink, stroke_width="2.1",
                         stroke_linejoin="round", stroke_linecap="round")
        symbol.extend(ET.fromstring("<g>" + glyph + "</g>"))
    return root


def build(out, flavor):
    palette = PALETTES[flavor]
    dark = flavor.endswith("Dark")
    ident = THEME if flavor == "Strawberry" else THEME + flavor
    theme_dir = out / ident
    theme_dir.mkdir(parents=True, exist_ok=True)
    save_svg(theme_dir / "decoration.svg", decoration(palette, dark))
    for name, glyph in GLYPHS.items():
        save_svg(theme_dir / (name + ".svg"), button(name, glyph, palette, dark))
    active_ink = ",".join(map(str, rgb(palette["ink"])))
    inactive_ink = ",".join(map(str, rgb(palette["muted"])))
    (theme_dir / (ident + "rc")).write_text(f"""[General]
TitleAlignment=Left
TitleVerticalAlignment=Center
ActiveTextColor={active_ink}
InactiveTextColor={inactive_ink}
Animation=0
UseTextShadow=false
Shadow=true
DecorationPosition=0
LeftButtons=M
RightButtons=IAX

[Layout]
BorderLeft=0
BorderRight=0
BorderBottom=0
TitleEdgeTop=1
TitleEdgeBottom=1
TitleEdgeLeft=5
TitleEdgeRight=5
TitleEdgeTopMaximized=0
TitleEdgeBottomMaximized=0
TitleEdgeLeftMaximized=0
TitleEdgeRightMaximized=0
TitleBorderLeft=7
TitleBorderRight=7
TitleHeight={BUTTON_SIZE}
ButtonWidth={BUTTON_SIZE}
ButtonHeight={BUTTON_SIZE}
ButtonSpacing=0
ButtonMarginTop=0
ButtonMarginTopMaximized=0
ExplicitButtonSpacer=8
PaddingLeft={SIDE_PADDING}
PaddingTop={TOP_PADDING}
PaddingRight={SIDE_PADDING}
PaddingBottom={BOTTOM_PADDING}
""", encoding="utf-8")
    display_flavor = flavor.removesuffix("Dark") + " Night" if dark else flavor
    label = "" if flavor == "Strawberry" else " · " + display_flavor
    ko_label = "" if flavor == "Strawberry" else " · " + palette["ko"]
    description = ("Dark pastel title bars with soft lower shadows and touch-sized controls" if dark else
                   "Milk-cream title bars with soft lower shadows and touch-sized controls")
    description_ko = ("차분한 밤색 제목 표시줄에 아래 그림자와 넉넉한 터치 버튼을 더했습니다" if dark else
                      "아래쪽에 부드러운 그림자가 맺힌 우윳빛 제목 표시줄과 터치 버튼")
    (theme_dir / "metadata.desktop").write_text(f"""[Desktop Entry]
Type=Service
Name=Marshmallow Touch{label}
Name[ko]=마시멜로 터치{ko_label}
Comment={description}
Comment[ko]={description_ko}
X-KDE-PluginInfo-Name={ident}
X-KDE-PluginInfo-Author=Marshmallow
X-KDE-PluginInfo-Version=0.1.0
X-KDE-PluginInfo-License=MIT
""", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT,
                        help="Aurorae themes directory (default: the packaged themes)")
    parser.add_argument("--palette", choices=tuple(PALETTES), help="rebuild one color")
    args = parser.parse_args()
    for flavor in ([args.palette] if args.palette else PALETTES):
        build(args.output_dir, flavor)
