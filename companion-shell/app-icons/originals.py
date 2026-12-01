#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Index application-provided icons once for the drawer and window list."""
from pathlib import Path
from urllib.parse import unquote, urlsplit
import json
import os
import re


def data_dirs():
    home = Path.home()
    data_home = Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share")
    system = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    paths = [data_home, *(Path(p) for p in system.split(":") if p),
             data_home / "flatpak/exports/share", home / ".local/share/flatpak/exports/share",
             Path("/var/lib/flatpak/exports/share")]
    return list(dict.fromkeys(p for p in paths if p.is_absolute()))


def icon_dirs(theme):
    # Scalable artwork and a 64px asset are suitable for both shell sizes.
    # Prefer downscaling at high DPI. Symbolic artwork is a final fallback.
    try:
        folders = list(theme.iterdir())
    except OSError:
        return []
    ranked = []
    for folder in folders:
        if folder.name == "scalable":
            rank = (0, 0)
        elif folder.name == "symbolic":
            rank = (3, 0)
        else:
            match = re.fullmatch(r"(\d+)x(\d+)(?:@(\d+))?", folder.name)
            if not match:
                continue
            size = min(int(match[1]), int(match[2])) * int(match[3] or 1)
            rank = (1, size - 64) if size >= 64 else (2, 64 - size)
        ranked.append((rank, folder / "apps"))
    return [folder for _, folder in sorted(ranked)]


def collect(folder, icons):
    try:
        files = sorted(folder.iterdir(), key=lambda item: (
            {".svg": 0, ".svgz": 1, ".png": 2, ".xpm": 3}.get(item.suffix.lower(), 4), item.name))
    except OSError:
        return
    for path in files:
        if path.suffix.lower() not in {".svg", ".svgz", ".png", ".xpm"} or not path.is_file():
            continue
        url = path.as_uri()
        icons.setdefault(path.stem, url)


def original_icons():
    data = data_dirs()
    themes = [Path.home() / ".icons/hicolor", *(root / "icons/hicolor" for root in data)]
    icons = {}
    for theme in dict.fromkeys(themes):
        for folder in icon_dirs(theme):
            collect(folder, icons)
    for root in data:
        collect(root / "pixmaps", icons)
    # Direct Icon=/path and file:///path entries need their original paths
    # even outside XDG icon directories. Cache the local-file check as well.
    for root in data:
        for desktop in (root / "applications").rglob("*.desktop"):
            try:
                with desktop.open(encoding="utf-8") as entry:
                    main = False
                    for raw_line in entry:
                        line = raw_line.strip()
                        if line.startswith("["):
                            main = line == "[Desktop Entry]"
                        elif main and line.startswith("Icon="):
                            name = line[5:].strip()
                            if name.startswith(("/", "file:///")):
                                path = Path(unquote(urlsplit(name).path)) if name.startswith("file:///") else Path(name)
                                if path.is_file():
                                    icons[name] = path.as_uri()
                            break
            except (OSError, UnicodeError, ValueError):
                continue
    return icons


if __name__ == "__main__":
    print(json.dumps(original_icons(), ensure_ascii=True, separators=(",", ":")))
