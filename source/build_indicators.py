"""Generate the standalone SVG elements used by Plasma Components' touch controls."""
import json
from pathlib import Path
import runpy
import xml.etree.ElementTree as ET

SOURCE = Path(__file__).resolve().parent
round_corner = runpy.run_path(str(SOURCE / "rounded_geometry.py"))["round_corner"]
DESIGN = json.loads((SOURCE / "design.json").read_text(encoding="utf-8"))
PALETTE = json.loads((SOURCE / "palettes.json").read_text(encoding="utf-8"))["Strawberry"]
TARGET = DESIGN["geometry"]["minimumTarget"]
RADIUS = DESIGN["geometry"]["radius"]


def add(parent, tag, **attrs):
    return ET.SubElement(parent, tag, {key.replace("_", "-"): str(value) for key, value in attrs.items()})


def color(role):
    return {"class": "ColorScheme-" + role, "fill": "currentColor"}


def document():
    root = ET.Element("svg", {"xmlns": "http://www.w3.org/2000/svg", "width": "640", "height": "300",
                              "viewBox": "0 0 640 300"})
    roles = {"Background": "window", "ButtonBackground": "card", "ViewBackground": "view",
             "Highlight": "tint", "ButtonFocus": "accent", "ButtonText": "ink"}
    add(root, "style", id="current-color-scheme", type="text/css").text = "\n".join(
        f".ColorScheme-{role} {{ color:{PALETTE[key]}; }}" for role, key in roles.items())
    return root


def disc(group, diameter, *, dy=0, **attrs):
    return add(group, "circle", cx=TARGET / 2, cy=TARGET / 2 + dy, r=diameter / 2, **attrs)


def shadow(group, diameter, pressed=False):
    depth = DESIGN["elevation"]["pressed" if pressed else "rest"]
    # Fixed circular geometry remains concentric while the shadow moves down.
    for fraction, weight in ((.75, .12), (.5, .19), (.25, .27), (0, .42)):
        spread = depth["blur"] * fraction
        disc(group, diameter + 2 * spread, dy=max(depth["y"], spread),
             fill="#493239", fill_opacity=round(depth["opacity"] * weight, 4))


def element(root, name, index):
    step = TARGET + 10
    g = add(root, "g", id=name, transform=f"translate({(index % 9) * step} {(index // 9) * step})")
    add(g, "rect", width=TARGET, height=TARGET, fill="#000", fill_opacity=0)
    return g


def ring(group, diameter, width=2):
    disc(group, diameter, **{"class": "ColorScheme-ButtonFocus", "fill": "none",
                            "stroke": "currentColor", "stroke_width": width})


def action_button():
    root = document()
    diameter = min(2 * RADIUS, TARGET - 8)
    for i, state in enumerate(("normal", "pressed", "shadow", "hover", "focus")):
        g = element(root, state, i)
        if state in ("shadow", "hover", "focus", "pressed"):
            shadow(g, diameter, state == "pressed")
        if state in ("normal", "pressed"):
            disc(g, diameter, **color("Highlight" if state == "pressed" else "ButtonBackground"))
        if state in ("hover", "focus"):
            ring(g, diameter + 4, 2 if state == "focus" else 1)
    return root


def track(root, prefix, x, y, radius, role):
    """Build nine tiles so rounded ends survive both orientations and arbitrary lengths."""
    middle = 8
    corner = f"M0 {radius} {round_corner(radius)} V{radius} Z"
    full = 2 * radius + middle
    for name, tx, ty, sx, sy in (
        ("topleft", 0, 0, 1, 1), ("topright", full, 0, -1, 1),
        ("bottomleft", 0, full, 1, -1), ("bottomright", full, full, -1, -1)):
        g = add(root, "g", id=prefix + "-" + name,
                transform=f"translate({x+tx} {y+ty}) scale({sx} {sy})")
        add(g, "path", d=corner, **color(role))
    for name, dx, dy, w, h in (
        ("top", radius, 0, middle, radius), ("bottom", radius, radius+middle, middle, radius),
        ("left", 0, radius, radius, middle), ("right", radius+middle, radius, radius, middle),
        ("center", radius, radius, middle, middle)):
        add(root, "rect", id=prefix+"-"+name, x=x+dx, y=y+dy, width=w, height=h, **color(role))


def switch():
    root = document()
    diameter = min(2 * RADIUS, TARGET - 8)
    for i, state in enumerate(("handle", "handle-pressed", "handle-active", "handle-hover", "handle-shadow", "handle-focus")):
        g = element(root, state, i)
        if state == "handle-shadow":
            shadow(g, diameter)
        elif state == "handle-focus":
            ring(g, diameter + 4)
        else:
            if state == "handle-pressed":
                shadow(g, diameter, True)
            role = {"handle-pressed": "Highlight", "handle-hover": "ButtonBackground"}.get(state, "ViewBackground")
            disc(g, diameter, **color(role))
    track(root, "inactive", 10, 140, RADIUS, "Highlight")
    track(root, "active", 90, 140, RADIUS, "ButtonFocus")
    add(root, "rect", id="hint-bar-size", x=190, y=140, width=TARGET+32, height=TARGET, fill="#f39")
    return root


def slider():
    root = document()
    diameter = min(2 * RADIUS, TARGET - 8)
    for i, direction in enumerate(("horizontal", "vertical")):
        for j, state in enumerate(("handle", "shadow", "hover", "focus")):
            g = element(root, direction+"-slider-"+state, 4*i+j)
            if state == "shadow":
                shadow(g, diameter)
            elif state == "focus":
                ring(g, diameter + 4)
            elif state == "hover":
                disc(g, diameter, **color("Highlight"), fill_opacity=.50)
            else:
                disc(g, diameter, **color("ButtonBackground"))
    track(root, "groove", 10, 140, 3, "Highlight")
    track(root, "groove-highlight", 80, 140, 3, "ButtonFocus")
    add(root, "rect", id="hint-handle-size", x=160, y=140, width=TARGET, height=TARGET, fill="#f39")
    return root


def build_indicators(base):
    widgets = Path(base) / "widgets"
    widgets.mkdir(parents=True, exist_ok=True)
    for name, make in (("actionbutton", action_button), ("switch", switch), ("slider", slider)):
        svg = make()
        ET.indent(svg)
        (widgets / (name + ".svg")).write_text(ET.tostring(svg, encoding="unicode") + "\n", encoding="utf-8")


if __name__ == "__main__":
    build_indicators(SOURCE.parent / "data/plasma/desktoptheme/org.marshmallow.soft")
