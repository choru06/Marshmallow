"""Measure the normal-urgency toast on both outputs captured by native_toast.py."""
import argparse
import json
from pathlib import Path

import cairo


class Capture:
    def __init__(self, path):
        self.image = cairo.ImageSurface.create_from_png(str(path))
        self.data = memoryview(self.image.get_data()).cast("I")
        self.stride = self.image.get_stride() // 4

    def rgb(self, x, y):
        pixel = self.data[y * self.stride + x]
        return (pixel >> 16 & 255, pixel >> 8 & 255, pixel & 255)


def check(profile, direction, palette):
    rows = json.loads((profile / f"tree-{direction}.json").read_text())
    pos = next(i for i, row in enumerate(rows)
               if row["role"] == "notification" and row["showing"])
    frame = next(row for row in reversed(rows[:pos])
                 if row["role"] == "frame" and row["depth"] < rows[pos]["depth"])
    x, y, w, h = frame["rect"]
    front = Capture(profile / f"toast-{direction}.png")
    back = Capture(profile / f"before-{direction}.png")
    width, height = front.image.get_width(), front.image.get_height()
    assert width == back.image.get_width() and height == back.image.get_height()
    assert 0 < x < x+w < width and 0 < y < y+h < height

    def distance(a, b):
        return max(abs(i-j) for i, j in zip(a, b))

    def visible_shadow(point, limit):
        positions = []
        for n in range(1, min(limit, 24) + 1):
            i, j = point(n)
            if distance(front.rgb(i, j), back.rgb(i, j)) >= 2:
                positions.append(n)
        return max(positions, default=0)

    top = visible_shadow(lambda n: (x+w//2, y-n), y)
    bottom = visible_shadow(lambda n: (x+w//2, y+h-1+n), height-y-h)
    assert bottom > top, (direction, top, bottom)

    def color(role):
        ink = palette[role].removeprefix("#")
        return tuple(bytes.fromhex(ink))

    # Check an interior area away from header buttons or body text. Translucent
    # pixels can differ by a few channel values from the source view color.
    interior = front.rgb(x+w//2, y+h-12)
    assert distance(interior, color("view")) <= 8, (direction, interior)
    colors = {front.rgb(i, j) for i in range(x+16, x+w-12) for j in range(y+16, y+h-12)}
    for role in ("ink", "card"):
        assert color(role) in colors, (direction, role)

    # The cutouts show the bare wallpaper or external shadow. An inset along the
    # diagonal reaches the surface, including at the top-right header controls.
    for i, sx in ((x, 1), (x+w-1, -1)):
        for j, sy in ((y, 1), (y+h-1, -1)):
            assert sum(front.rgb(i, j)) <= sum(back.rgb(i, j))
            assert distance(front.rgb(i+15*sx, j+15*sy), color("view")) <= 8
    print(f"{direction}: {width}x{height}, frame={(x,y,w,h)}, surface={interior}, "
          f"shadow at channel delta >= 2: top={top}, bottom={bottom}")
    return w, h


def main():
    root = Path(__file__).resolve().parents[2]
    palettes = json.loads((root / "source/palettes.json").read_text())
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("--palette", choices=palettes, default="Strawberry")
    args = parser.parse_args()
    boxes = [check(args.profile, side, palettes[args.palette]) for side in ("landscape", "portrait")]
    assert boxes[0] == boxes[1], boxes


if __name__ == "__main__":
    main()
