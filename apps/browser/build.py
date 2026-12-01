#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""공통 팔레트에서 Firefox·Chromium용 정적 테마를 생성하거나 대조합니다."""
import argparse
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
PALETTES = HERE.parents[1] / "source" / "palettes.json"

FIREFOX_COLORS = {
    "frame": "tint",
    "frame_inactive": "window",
    "tab_background_text": "ink",
    "tab_selected": "view",
    "tab_text": "ink",
    "tab_line": "view",
    "toolbar": "card",
    "toolbar_text": "ink",
    "toolbar_top_separator": "card",
    "toolbar_bottom_separator": "card",
    "toolbar_field": "view",
    "toolbar_field_text": "ink",
    "toolbar_field_border": "view",
    "toolbar_field_focus": "view",
    "toolbar_field_text_focus": "ink",
    "toolbar_field_border_focus": "accent",
    "toolbar_field_highlight": "tint",
    "toolbar_field_highlight_text": "ink",
    "icons": "ink",
    "icons_attention": "accent",
    "button_background_hover": "window",
    "button_background_active": "tint",
    "popup": "view",
    "popup_text": "ink",
    "popup_border": "view",
    "popup_highlight": "tint",
    "popup_highlight_text": "ink",
    "sidebar": "window",
    "sidebar_text": "ink",
    "sidebar_border": "window",
    "sidebar_highlight": "tint",
    "sidebar_highlight_text": "ink",
    "ntp_background": "window",
    "ntp_card_background": "card",
    "ntp_text": "ink",
}

CHROMIUM_COLORS = {
    "frame": "tint",
    "frame_inactive": "window",
    "background_tab": "tint",
    "background_tab_inactive": "window",
    "tab_background_text": "ink",
    "tab_background_text_inactive": "ink",
    "tab_text": "ink",
    "toolbar": "card",
    "toolbar_text": "ink",
    "toolbar_button_icon": "accent",
    "bookmark_text": "ink",
    "omnibox_background": "view",
    "omnibox_text": "ink",
    "ntp_background": "window",
    "ntp_text": "ink",
    "ntp_link": "accent",
    "ntp_header": "muted",
}


def manifests(flavour, palette):
    metadata = {"name": f"마시멜로 · {palette['ko']}", "version": "0.1.0"}
    firefox_colors = {key: palette[token] for key, token in FIREFOX_COLORS.items()}
    yield "firefox", {
        "manifest_version": 2,
        **metadata,
        "browser_specific_settings": {
            "gecko": {"id": f"marshmallow-{flavour.lower()}@themes.invalid"}
        },
        "theme": {
            "colors": firefox_colors,
            "properties": {"color_scheme": "dark" if flavour.endswith("Dark") else "light",
                           "content_color_scheme": "system"},
        },
    }
    chromium_colors = {
        key: list(bytes.fromhex(palette[token][1:]))
        for key, token in CHROMIUM_COLORS.items()
    }
    yield "chromium", {
        "manifest_version": 3,
        **metadata,
        "theme": {"colors": chromium_colors},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=HERE, help="생성물 기준 폴더")
    parser.add_argument("--check", action="store_true", help="파일을 쓰지 않고 생성물 대조")
    args = parser.parse_args()
    palettes = json.loads(PALETTES.read_text(encoding="utf-8"))
    night = json.loads(PALETTES.with_name("dark-palettes.json").read_text(encoding="utf-8"))
    palettes.update({name + "Dark": colours for name, colours in night.items()})
    failures = []
    for flavour, palette in palettes.items():
        for browser, manifest in manifests(flavour, palette):
            target = args.output / browser / flavour / "manifest.json"
            data = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
            if args.check:
                if not target.is_file() or target.read_bytes() != data:
                    failures.append(f"원본과 다른 생성물 · {target}")
                elif set(target.parent.iterdir()) != {target}:
                    failures.append(f"테마 폴더에 다른 파일이 있습니다 · {target.parent}")
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
    if failures:
        parser.exit(1, "\n".join(failures) + "\n")
    print(f"브라우저 테마 {len(palettes) * 2}개 " + ("대조 완료" if args.check else "생성 완료"))


if __name__ == "__main__":
    main()
