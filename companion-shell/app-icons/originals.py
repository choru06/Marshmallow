#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Index application-provided icons once for the drawer and window list."""
from pathlib import Path
from urllib.parse import unquote, urlsplit
import json
import os
import re
import stat


def data_dirs(environment=None):
    env = os.environ if environment is None else environment
    home = Path(env.get("HOME") or Path.home())
    data_home = Path(env.get("XDG_DATA_HOME") or home / ".local/share")
    if not data_home.is_absolute():
        data_home = home / ".local/share"
    system = env.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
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


def original_icons(environment=None):
    env = os.environ if environment is None else environment
    home = Path(env.get("HOME") or Path.home())
    data = data_dirs(env)
    themes = [home / ".icons/hicolor", *(root / "icons/hicolor" for root in data)]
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
                # A malformed desktop entry must not block the entire icon
                # scan. Inspect the opened descriptor and bound the read too.
                descriptor = os.open(desktop, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
                with os.fdopen(descriptor, "rb") as entry:
                    info = os.fstat(entry.fileno())
                    if not stat.S_ISREG(info.st_mode) or info.st_size > 128 * 1024:
                        continue
                    content = entry.read(128 * 1024 + 1)
                    if len(content) > 128 * 1024:
                        continue
                    main = False
                    for raw_line in content.decode("utf-8").splitlines():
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
