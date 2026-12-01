"""Recompose the editable landscape artwork for 16:10 and portrait tablet displays."""
from pathlib import Path
import re
import subprocess
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", NS)


def variant(name, portrait):
    tree = ET.parse(ROOT / f"art/{name}.svg")
    width, height = (800, 1280) if portrait else (1280, 800)
    svg = tree.getroot()
    svg.set("viewBox", f"0 0 {width} {height}")
    svg.set("width", str(width))
    svg.set("height", str(height))
    for item in svg:
        tag = item.tag.split("}")[-1]
        if tag == "rect":
            item.set("width", str(width))
            item.set("height", str(height))
        elif tag == "path":
            # Preserve a broad foreground and keep the ridgeline below active windows.
            item.set("transform", "translate(0 351.2) scale(.625 1.29)" if portrait else "translate(0 80)")
        elif tag == "circle":
            item.set("cx", f'{float(item.get("cx")) * width / 1280:g}')
            item.set("cy", f'{float(item.get("cy")) * height / 720:g}')
        elif tag == "g":
            pos = re.fullmatch(r"translate\(([\d.]+) ([\d.]+)\) scale\(([\d.]+)\)", item.get("transform"))
            x, y, scale = map(float, pos.groups())
            if portrait and y in (585, 589):
                x, y = ((516, 1104) if y == 585 else (634, 1110))
            elif portrait:
                x *= width / 1280
                y = y * 1.29 + 351.2 if y > 540 else y * height / 720
            else:
                y += 80 if y > 480 else 35
            item.set("transform", f"translate({x:g} {y:g}) scale({scale:g})")
    ET.indent(tree)
    target = ROOT / f'art/{name}-{"Portrait" if portrait else "Landscape"}.svg'
    tree.write(target, encoding="utf-8", xml_declaration=True)
    w, h = width * 2, height * 2
    png = ROOT / f"data/wallpapers/org.marshmallow.{name.lower()}.wallpaper/contents/images/{w}x{h}.png"
    subprocess.run(["rsvg-convert", "-w", str(w), "-h", str(h), "-o", str(png), str(target)], check=True)


if __name__ == "__main__":
    for flavour in ("Strawberry", "Cream", "Lavender", "Mint"):
        variant(flavour, False)
        variant(flavour, True)
