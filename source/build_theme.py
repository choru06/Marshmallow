"""Rebuild only the theme's color schemes, metadata and editable FrameSvg files."""
from pathlib import Path
import json
import runpy
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
STYLE = "org.marshmallow.soft"
PALETTES = json.loads((ROOT / "source/palettes.json").read_text())
DARK_PALETTES = json.loads((ROOT / "source/dark-palettes.json").read_text())
VERSION = "0.1.0"
DESIGN = json.loads((ROOT / "source/design.json").read_text(encoding="utf-8"))
RADIUS = DESIGN["geometry"]["radius"]
round_corner = runpy.run_path(str(ROOT / "source/rounded_geometry.py"))["round_corner"]


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")


def metadata(path, name, korean, description, **fields):
    plugin = {"Id": path.name, "Name": name, "Name[ko]": korean,
              "Description": description, "Version": VERSION, "License": "MIT",
              "Authors": [{"Name": "Marshmallow"}]}
    write(path / "metadata.json", json.dumps({"KPlugin": plugin, **fields}, ensure_ascii=False, indent=2) + "\n")


def rgb(value):
    return ",".join(str(int(value[i:i + 2], 16)) for i in (1, 3, 5))


def scheme(name, p, night=False):
    def group(title, values):
        return "[" + title + "]\n" + "".join(f"{k}={v}\n" for k, v in values.items()) + "\n"

    suffix = "Dark" if night else ""
    label = name + (" Dark" if night else "")
    sections = [group("General", {"ColorScheme": "Marshmallow" + name + suffix, "Name": "Marshmallow " + label,
                                  "Name[ko]": "마시멜로 · " + p["ko"], "shadeSortColumn": "true"}),
                group("KDE", {"contrast": "4"}),
                group("ColorEffects:Inactive", {"Enable": "false", "ChangeSelectionColor": "true"}),
                group("ColorEffects:Disabled", {"ColorEffect": 0, "ContrastEffect": 1, "ContrastAmount": 0.55,
                                                "IntensityEffect": 0})]
    large = {"Window": (p["window"], p["card"]), "View": (p["view"], p["window"]),
             "Button": (p["card"], p["tint"]), "Header": (p["card"], p["window"]),
             "Header][Inactive": (p["window"], p["view"]), "Tooltip": (p["card"], p["tint"]),
             "Selection": (p["tint"], p["card"]),
             "Complementary": (p["view"], p["window"]) if night else (p["ink"], "#483E45")}
    for role, (base, alt) in large.items():
        complementary = role == "Complementary" and not night
        dark = night or complementary
        fg = "#FFF9F0" if complementary else p["ink"]
        accent = "#FFE4AE" if complementary else p["accent"]
        muted = "#E1CFC4" if complementary else (p["ink"] if role == "Selection" else p["muted"])
        colors = {"BackgroundNormal": base, "BackgroundAlternate": alt, "ForegroundNormal": fg,
                  "ForegroundInactive": muted, "ForegroundActive": accent, "ForegroundLink": accent,
                  "ForegroundVisited": "#EBD3FF" if dark else "#704779",
                  "ForegroundPositive": "#ACEECC" if dark else "#265B45",
                  "ForegroundNeutral": "#FFDDA0" if dark else "#734A15",
                  "ForegroundNegative": "#FFC9D1" if dark else "#8F3545",
                  "DecorationFocus": accent, "DecorationHover": accent}
        sections.append(group("Colors:" + role, {k: rgb(v) for k, v in colors.items()}))
    wm = {"activeBackground": p["card"], "activeBlend": p["card"], "activeForeground": p["ink"],
          "inactiveBackground": p["window"], "inactiveBlend": p["window"], "inactiveForeground": p["muted"]}
    sections.append(group("WM", {k: rgb(v) for k, v in wm.items()}))
    write(DATA / f"color-schemes/Marshmallow{name}{suffix}.colors", "".join(sections))


def node(parent, tag, **attrs):
    return ET.SubElement(parent, tag, {k.replace("_", "-"): str(v) for k, v in attrs.items()})


# The center is stretched. Corners retain their native logical-pixel geometry.
CENTER_SIZE = 16
NO_OUTSET = (0, 0, 0, 0)
SIDES = ("left", "top", "right", "bottom")

# Optical depth from the centre of a shadow tile to its outer edge. The straight
# gradients and the corner contours sample the same profile on their shared seam.
FALLOFF = ((0, 0.24), (0.46, 0.235), (0.60, 0.175), (0.70, 0.11),
           (0.78, 0.061), (0.86, 0.027), (0.94, 0.007), (1, 0))
SHADOW_INK = "#4A3A40"


def quadrant(cx, cy, rx, ry=None):
    """Filled quarter-superellipse, from its left tangent to its top tangent."""
    x = cx - rx
    return f"M {x:.5f},{cy} {round_corner(rx, ry)} V {cy} Z"


def shadow_contours(strength):
    """Yield nested outlines matching the edge gradient to one alpha byte."""
    previous = 0
    for level in range(1, round(255 * FALLOFF[0][1] * strength) + 1, 2):
        threshold = (level + previous) / (2 * 255 * strength)
        for (start, high), (end, low) in zip(FALLOFF, FALLOFF[1:]):
            if low <= threshold <= high:
                position = start + (end - start) * (high - threshold) / (high - low)
                # A smaller shape is painted over every preceding one.
                yield position, (level - previous) / (255 - previous)
                break
        previous = level


def shadow_paint(svg, radius, outset, strength, drop):
    # Keep the native content, mask, and shadow frame dimensions fixed. The
    # lower penumbra uses a gentler shoulder and the top face remains unshaded.
    left, top, right, bottom = outset
    def lower_spread(distance):
        return distance + (drop / radius) * distance * distance * (1 - distance)
    defs = node(svg, "defs")
    for name, padding in zip(SIDES, outset):
        horizontal = name in ("left", "right")
        length = radius + padding
        gradient = node(defs, "linearGradient", id=name + "-falloff",
                        gradientUnits="userSpaceOnUse", x1=length if horizontal else 0,
                        y1=0 if horizontal else length, x2=0, y2=0)
        for offset, alpha in FALLOFF:
            if name == "top":
                alpha = 0
            elif name == "bottom":
                # Widen the lower falloff while preserving its opacity where
                # it meets the face. The same mapping is used for the corners.
                distance = ((radius + padding) * offset - radius) / padding
                if distance > 0:
                    offset = (radius + padding * lower_spread(distance)) / length
            node(gradient, "stop", offset=round(offset, 6), stop_color=SHADOW_INK,
                 stop_opacity=round(alpha * strength, 4))

    for px, py in dict.fromkeys(((left, top), (right, top), (left, bottom), (right, bottom))):
        w, h = radius + px, radius + py
        mask_id = f"curve-alpha-{px}-{py}"
        mask = node(defs, "mask", id=mask_id, x=0, y=0, width=w, height=h,
                    maskUnits="userSpaceOnUse", maskContentUnits="userSpaceOnUse")
        g = node(mask, "g", fill="#ffffff", fill_rule="evenodd")
        cutout = quadrant(w, h, radius)
        for scale, opacity in shadow_contours(strength):
            rx = max(radius, w * scale)
            # Upper corners meet the top edge at the unshaded face itself.
            # Their lateral ends still match the straight side shadow.
            lower_distance = max(0, (h * scale - radius) / py)
            ry = radius + (py * lower_spread(lower_distance) if py == bottom else 0)
            if rx == ry == radius:
                break
            node(g, "path", d=quadrant(w, h, rx, ry) + " " + cutout,
                 fill_opacity=round(opacity, 6))
        # Tint the assembled alpha mask once to preserve 8-bit colour at joins.
        node(defs, "path", id=f"shadow-curve-{px}-{py}",
             d=quadrant(w, h, w, h) + " " + cutout, fill=SHADOW_INK,
             fill_rule="evenodd", mask=f"url(#{mask_id})")


def hints(svg, prefix, kind, origin, values):
    x, y = origin
    for side, amount in zip(SIDES, values):
        horizontal = side in ("left", "right")
        width, height = (amount, 1) if horizontal else (1, amount)
        node(svg, "rect", id=f"{prefix}hint-{side}-{kind}", x=x, y=y,
             width=width, height=height, fill="#dd4090")
        x += width + 2


def frame(svg, prefix, origin, radius, outset, face=None, shadow=False, ring=None, marker=None):
    """Build an independent face, its mask, a shadow, or the combined widget frame."""
    x, y = origin
    left, top, right, bottom = outset
    c = CENTER_SIZE
    width = left + 2 * radius + c + right
    height = top + 2 * radius + c + bottom

    def piece(name, ox, oy, sx, sy):
        return node(svg, "g", id=prefix + name,
                    transform=f"translate({x + ox},{y + oy}) scale({sx},{sy})")

    for name, ox, oy, sx, sy, px, py in (
        ("topleft", 0, 0, 1, 1, left, top), ("topright", width, 0, -1, 1, right, top),
        ("bottomleft", 0, height, 1, -1, left, bottom),
        ("bottomright", width, height, -1, -1, right, bottom),
    ):
        g = piece(name, ox, oy, sx, sy)
        w, h = radius + px, radius + py
        if px or py:
            # Preserve the full logical tile even when its outermost pixels are clear.
            node(g, "rect", width=w, height=h, fill="none")
        if shadow:
            node(g, "use", **{"xlink:href": f"#shadow-curve-{px}-{py}"})
        if face:
            node(g, "path", d=quadrant(w, h, radius), **face)
        if ring:
            band = quadrant(w, h, radius) + " " + quadrant(w, h, radius - 2)
            node(g, "path", d=band, fill_rule="evenodd", **ring)
        if marker and name == "bottomleft" and marker[0] <= 6:
            # A corner tile is never stretched along a task button. Small task
            # indicators stay circular on both icon-only and full-width tasks.
            diameter, ink = marker
            node(g, "circle", cx=w - 3, cy=py + 5, r=diameter / 2, **ink)

    for name, ox, oy, sx, sy, padding in (
        ("left", 0, top + radius, 1, 1, left),
        ("right", width, top + radius, -1, 1, right),
        ("top", left + radius, 0, 1, 1, top),
        ("bottom", left + radius, height, 1, -1, bottom),
    ):
        g = piece(name, ox, oy, sx, sy)
        vertical = name in ("left", "right")
        w, h = (padding + radius, c) if vertical else (c, padding + radius)
        # Even a transparent tile has a full logical extent in KSvg/KWindowShadow.
        if padding or ring or marker:
            node(g, "rect", width=w, height=h, fill="none")
        if shadow:
            node(g, "rect", width=padding if vertical else c, height=c if vertical else padding,
                 fill=f"url(#{name}-falloff)")
        if face:
            node(g, "rect", x=padding if vertical else 0, y=0 if vertical else padding,
                 width=radius if vertical else c, height=c if vertical else radius, **face)

        if ring:
            node(g, "rect", x=padding if vertical else 0, y=0 if vertical else padding,
                 width=2 if vertical else c, height=c if vertical else 2, **ring)
        if marker and name == "bottom" and marker[0] > 6:
            marker_width, ink = marker
            node(g, "rect", x=(c - marker_width) / 2, y=padding + 2, width=marker_width,
                 height=3, **ink)

    node(svg, "rect", id=prefix + "center", x=x + left + radius, y=y + top + radius,
         width=c, height=c, **(face or {"fill": "none"}))


def atlas(width, height):
    svg = ET.Element("svg", {"xmlns": "http://www.w3.org/2000/svg",
                             "xmlns:xlink": "http://www.w3.org/1999/xlink", "width": str(width),
                             "height": str(height), "viewBox": f"0 0 {width} {height}"})
    strawberry = PALETTES["Strawberry"]
    roles = {"Background": "window", "ViewBackground": "view", "ButtonBackground": "card",
             "ButtonText": "ink", "Text": "ink", "Highlight": "tint", "ButtonFocus": "accent"}
    style = node(svg, "style", id="current-color-scheme", type="text/css")
    style.text = " ".join(f".ColorScheme-{key} {{color:{strawberry[value]};}}"
                          for key, value in roles.items())
    return svg


def paint(role, alpha=1):
    return {"class": "ColorScheme-" + role, "fill": "currentColor", "fill-opacity": alpha}


def controls(folder):
    rest = DESIGN["elevation"]["rest"]
    side = max(1, round(rest["blur"] * .6))
    outset = (side, 1, side, rest["blur"])
    target = DESIGN["geometry"]["minimumTarget"]
    # A 16px label or icon plus this padding gives an implicit 48px touch control.
    pad = (target - 16) // 2
    content = (pad, pad, pad, pad)
    # Nonzero vectors keep the hint discoverable in Qt; KSvg rounds these to 0px.
    zero_margin = (.001, .001, .001, .001)

    milk = paint("ButtonBackground")
    light = paint("ViewBackground")
    selected = paint("Highlight")
    focus = paint("ButtonFocus")
    hover = paint("ButtonFocus", .11)
    normal_marker = (6, paint("ButtonText", .56))
    active_marker = (12, focus)

    def new_sheet(count):
        svg = atlas(4 * 90, ((count + 3) // 4) * 90)
        shadow_paint(svg, RADIUS, outset, rest["opacity"] / .14, rest["y"])
        node(svg, "rect", id="hint-stretch-borders", x=0, y=0, width=1, height=1, fill="none")
        return svg

    def state(svg, index, name, *, face=None, external=NO_OUTSET, elevation=False,
              ring=None, marker=None, margins=None):
        x, y = 3 + (index % 4) * 90, 3 + (index // 4) * 90
        prefix = name + "-" if name else ""
        frame(svg, prefix, (x, y), RADIUS, external, face=face, shadow=elevation,
              ring=ring, marker=marker)
        if margins is not None:
            hints(svg, prefix, "margin", (x, y + 63), margins)

    def save(svg, name):
        ET.indent(svg)
        write(folder / (name + ".svg"), ET.tostring(svg, encoding="unicode") + "\n")

    # RaisedButtonBackground lays the shadow out separately and suppresses it on
    # press. FlatButtonBackground shows its idle shadow when hover falls back to
    # "normal"; the face itself is visible on hover. Both retain a keyboard ring.
    svg = new_sheet(8)
    state(svg, 0, "normal", face=milk, margins=content)
    state(svg, 1, "pressed", face=selected, marker=active_marker, margins=content)
    state(svg, 2, "hover", face=hover, margins=zero_margin)
    state(svg, 3, "focus", ring=focus, margins=(2, 2, 2, 2))
    state(svg, 4, "toolbutton-focus", ring=focus, margins=(2, 2, 2, 2))
    state(svg, 5, "toolbutton-pressed", face=selected, marker=active_marker, margins=content)
    state(svg, 6, "shadow", external=outset, elevation=True, margins=outset)
    state(svg, 7, "mask-normal", face={"fill": "#000000"})
    save(svg, "button")

    # TaskTools requests the bare frame for a pinned launcher and uses "focus"
    # for the active window. Directional lookups fall back to these shared states.
    tasks = [
        ("", milk, None), ("launcher-hover", light, None),
        ("normal", milk, normal_marker), ("hover", light, normal_marker),
        ("focus", selected, active_marker), ("focus-hover", light, active_marker),
        ("minimized", paint("ButtonBackground", .66), (4, paint("ButtonText", .4))),
        ("minimized-hover", light, (4, paint("ButtonText", .65))),
        ("attention", selected, (14, focus)), ("attention-hover", light, (14, focus)),
        ("progress", paint("ButtonFocus", .22), None),
    ]
    svg = new_sheet(len(tasks))
    for index, (name, face, marker) in enumerate(tasks):
        state(svg, index, name, face=face, external=outset, elevation=True,
              marker=marker, margins=(4, 4, 4, 4))
    save(svg, "tasks")

    svg = new_sheet(4)
    node(svg, "rect", id="hint-focus-over-base", x=1, y=0, width=1, height=1, fill="none")
    state(svg, 0, "base", face=light, external=outset, elevation=True, margins=content)
    state(svg, 1, "hover", face=hover, external=outset, margins=zero_margin)
    state(svg, 2, "focus", external=outset, marker=active_marker, margins=zero_margin)
    state(svg, 3, "focusframe", external=outset, ring=focus, margins=zero_margin)
    save(svg, "lineedit")

    svg = new_sheet(4)
    state(svg, 0, "normal", face=milk, external=outset, elevation=True, margins=content)
    state(svg, 1, "pressed", face=selected, external=outset, marker=active_marker, margins=content)
    state(svg, 2, "hover", face=hover, external=outset, margins=zero_margin)
    state(svg, 3, "section", face=light, margins=content)
    save(svg, "listitem")

    svg = new_sheet(4)
    state(svg, 0, "normal", face=milk, external=outset, elevation=True, margins=content)
    state(svg, 1, "selected", face=selected, external=outset, marker=active_marker, margins=content)
    state(svg, 2, "hover", face=hover, external=outset, margins=zero_margin)
    state(svg, 3, "selected+hover", face=selected, external=outset, ring=focus, margins=content)
    save(svg, "viewitem")


def surface(path, radius, margins, opacity, role, outset, *, widget=False, panel=False):
    svg = atlas(390, 132)
    panel_depth = DESIGN["elevation"]["panel"]
    shadow_paint(svg, radius, outset, panel_depth["opacity"] / .14, panel_depth["y"])
    fill = {"class": "ColorScheme-" + role, "fill": "currentColor", "fill-opacity": opacity}
    # Plasma composites panel/dialog/tooltip shadows separately. Desktop applets
    # paint only their default widgets/background frame, so it carries its shadow.
    face_outset = outset if widget else NO_OUTSET
    frame(svg, "", (4, 4), radius, face_outset, face=fill, shadow=widget)
    frame(svg, "mask-", (102, 4), radius, face_outset, face={"fill": "#000000"})
    frame(svg, "shadow-", (200, 4), radius, outset, shadow=True)
    hints(svg, "", "margin", (4, 90), tuple(a + b for a, b in zip(margins, face_outset)))
    if widget:
        hints(svg, "", "inset", (4, 111), outset)
    hints(svg, "shadow-", "margin", (200, 90), outset)
    hints(svg, "shadow-", "inset", (200, 111), outset)
    if panel:
        # Panel.qml reads these four margins independently in floating mode.
        frame(svg, "floating-", (298, 4), radius, NO_OUTSET, face=fill)
        edge_gap = DESIGN["geometry"]["spacing"][3]
        hints(svg, "floating-", "margin", (298, 90), (edge_gap,) * 4)
        # Thick-panel metrics are an independent padding query in Panel.qml.
        node(svg, "rect", id="thick-center", x=370, y=4, width=16, height=16, fill="none")
        hints(svg, "thick-", "margin", (298, 111), (8, 4, 8, 4))

    ET.indent(svg)
    write(path, ET.tostring(svg, encoding="unicode") + "\n")


def build_style():
    base = DATA / "plasma/desktoptheme" / STYLE
    metadata(base, "Marshmallow", "마시멜로", "Rounded, milky surfaces with soft lower shadows.",
             **{"X-Plasma-API": "5.0"})
    write(base / "plasmarc", "[Settings]\nfallbackTheme=default\n\n[AdaptiveTransparency]\nenabled=true\n")
    # Distances are in logical pixels and ordered left, top, right, bottom.
    panel_depth = DESIGN["elevation"]["panel"]
    side = round(.6 * panel_depth["blur"])
    panel_outset = (side, max(1, round(panel_depth["blur"] / 5)), side, panel_depth["blur"] - 1)
    surfaces = [
        ("widgets/panel-background", (11, 4, 11, 4), "Background", panel_outset),
        ("dialogs/background", (20, 20, 20, 20), "ViewBackground", (10, 4, 10, 16)),
        ("widgets/tooltip", (10, 7, 10, 7), "ButtonBackground", (6, 2, 6, 9)),
        ("widgets/background", (12, 12, 12, 12), "Background", (7, 3, 7, 11)),
    ]
    for variant, alpha in [("", .95), ("translucent", .90), ("solid", 1), ("opaque", 1)]:
        for name, margins, role, outset in surfaces:
            surface(base / variant / (name + ".svg"), RADIUS, margins, alpha, role, outset,
                    widget=name == "widgets/background", panel=name == "widgets/panel-background")
    controls(base / "widgets")
    # Resolve the sibling generator relative to this source, including when a
    # release check runs this module by file path from another directory.
    build_indicators = runpy.run_path(str(ROOT / "source/build_indicators.py"))["build_indicators"]
    build_indicators(base)


def global_theme(name, palette, night):
    family_id = "org.marshmallow." + name.lower()
    folder = DATA / "plasma/look-and-feel" / (family_id + (".dark" if night else ""))
    suffix = "Dark" if night else ""
    style_name = name + (" Night" if night else "")
    description = ("Night Plasma style, " if night else "Pastel Plasma style, ") + name.lower() + " colors and matching wallpaper."
    metadata(folder, "Marshmallow · " + style_name, "마시멜로 · " + palette["ko"], description,
             KPackageStructure="Plasma/LookAndFeel", **{"X-Plasma-APIVersion": "2"})
    decoration = "MarshmallowTouch" + (name + suffix if night or name != "Strawberry" else "")
    defaults = (f"[kdeglobals][General]\nColorScheme=Marshmallow{name}{suffix}\n\n"
                "[kdeglobals][Icons]\nTheme=MarshmallowPaper\n\n"
                f"[plasmarc][Theme]\nname={STYLE}\n\n"
                "[kwinrc][org.kde.kdecoration2]\nlibrary=org.kde.kwin.aurorae.v2\n"
                f"theme=__aurorae__svg__{decoration}\n\n[Wallpaper]\nImage={family_id}.wallpaper\n")
    write(folder / "contents/defaults", defaults)
    scheme(name, palette, night=night)


def main():
    build_style()
    for name, palette in PALETTES.items():
        global_theme(name, palette, night=False)
        global_theme(name, DARK_PALETTES[name], night=True)
    metadata(DATA/"plasma/layout-templates/org.marshmallow.islands",
             "Marshmallow · Two islands","마시멜로 · 두 개의 섬",
             "Add a corner status panel and a centered floating dock.",
             KPackageStructure="Plasma/LayoutTemplate",
             **{"X-Plasma-ContainmentCategories":["panel"], "X-Plasma-Shell":"plasmashell"})


if __name__ == "__main__":
    main()
