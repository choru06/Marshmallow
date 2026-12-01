#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""공용 팔레트로 GTK 3.24 테마를 생성하거나 배포본과 비교합니다."""
import argparse
import json
from pathlib import Path
from string import Template

HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="파일을 쓰지 않고 일치 여부 확인")
    args = parser.parse_args()
    source = HERE.parent.parent / "source"
    palettes = json.loads((source / "palettes.json").read_text(encoding="utf-8"))
    dark_palettes = json.loads((source / "dark-palettes.json").read_text(encoding="utf-8"))
    design = json.loads((source / "design.json").read_text(encoding="utf-8"))
    geometry = design["geometry"]
    target = geometry["minimumTarget"]
    knob_margin = target // 6
    properties = {"radius": f"{geometry['radius']}px", "target": f"{target}px",
                  "knob_margin": f"{knob_margin}px", "knob_size": f"{target - 2 * knob_margin}px"}
    for state in ("rest", "panel", "pressed"):
        shadow = design["elevation"][state]
        properties[state] = (f"0 {shadow['y']}px {shadow['blur']}px "
                             f"alpha(@theme_fg_color, {shadow['opacity']})")
    template = Template((HERE / "gtk.css.in").read_text(encoding="utf-8"))
    stale = []
    for filename, shades in (("gtk.css", palettes), ("gtk-dark.css", dark_palettes)):
        values = dict(properties)
        if filename == "gtk-dark.css":
            for state in ("rest", "panel", "pressed"):
                values[state] = properties[state].replace("@theme_fg_color", "#110e10")
        for name, colours in shades.items():
            path = HERE / "themes" / f"Marshmallow-{name}" / "gtk-3.0" / filename
            css = template.substitute(colours, base_css=filename, **values)
            if args.check:
                if not path.is_file() or path.read_bytes() != css.encode("utf-8"):
                    stale.append(str(path.relative_to(HERE)))
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(css.encode("utf-8"))
    if stale:
        raise SystemExit("다시 생성할 파일\n" + "\n".join(stale))


if __name__ == "__main__":
    main()
