#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Index application-provided icons once for the drawer and window list."""
from pathlib import Path
from urllib.parse import unquote, urlsplit
import configparser
import json
import os
import re
import stat
import sys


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


ICON_INDEX_LIMIT = 512 * 1024
DESKTOP_ENTRY_LIMIT = 128 * 1024
ICON_FORMAT_ORDER = {'.svg': 0, '.svgz': 1, '.png': 2, '.xpm': 3}
UNREAD_DECLARATION = object()
# Negative prefilter only: localized keys always use the full parser.
ABSOLUTE_ICON_ASSIGNMENT = re.compile(r"Icon\s*=\s*(?:/|file:///)")


def read_regular_text(path, limit):
    """Bound local configuration reads, even if a path is replaced by a FIFO."""
    descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(descriptor, "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            return None
        content = source.read(limit + 1)
    if len(content) > limit:
        return None
    return content.decode("utf-8")


def theme_index(theme):
    index = configparser.RawConfigParser(interpolation=None, strict=False)
    try:
        content = read_regular_text(theme / "index.theme", ICON_INDEX_LIMIT)
        if content is None:
            return None
        index.read_string(content)
        if not index.has_option("Icon Theme", "Directories"):
            return None
    except (OSError, UnicodeError, configparser.Error):
        return None
    return index


def declared_dirs(theme, index=None):
    """Read an icon theme's declared application artwork directories."""
    if index is None:
        index = theme_index(theme)
    if index is None:
        return None
    names = (index.get("Icon Theme", "Directories", fallback="") + ","
             + index.get("Icon Theme", "ScaledDirectories", fallback="")).split(",")
    ranked = []
    for name in dict.fromkeys(name.strip() for name in names if name.strip()):
        relative = Path(name)
        if relative.is_absolute() or ".." in relative.parts or not index.has_section(name):
            continue
        # Retain application originals, rather than substituting a MIME/action
        # icon with the same name. Context is optional in the theme format.
        if index.get(name, "Context", fallback="") not in ("", "Applications"):
            continue
        try:
            size = index.getint(name, "Size")
            scale = index.getint(name, "Scale", fallback=1)
        except (ValueError, configparser.Error):
            continue
        if size <= 0 or scale <= 0:
            continue
        kind = index.get(name, "Type", fallback="Threshold")
        if "symbolic" in relative.parts:
            rank = (3, 0)
        elif kind == "Scalable":
            rank = (0, 0)
        elif kind in ("Fixed", "Threshold"):
            pixels = size * scale
            rank = (1, pixels - 64) if pixels >= 64 else (2, 64 - pixels)
        else:
            continue
        ranked.append((rank, relative))
    return sorted(ranked)


def icon_dirs(theme, declared=UNREAD_DECLARATION):
    # Scalable artwork and a 64px asset are suitable for both shell sizes.
    # Prefer downscaling at high DPI. Symbolic artwork is a final fallback.
    # None is an explicit negative result from original_icons' shared scan.
    # Only a caller that omitted the argument needs to read index.theme here.
    if declared is UNREAD_DECLARATION:
        declared = declared_dirs(theme)
    if declared is not None:
        return [theme / relative for _, relative in declared]
    # Partial user/Flatpak hicolor installations can omit index.theme. Keep the
    # conventional layout usable when no readable declaration is installed.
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
            if size <= 0:
                continue
            rank = (1, size - 64) if size >= 64 else (2, 64 - size)
        ranked.append((rank, folder / "apps"))
    return [folder for _, folder in sorted(ranked)]


def is_icon_file(entry):
    return entry.is_file(follow_symlinks=True)


def collect(folder, icons, limit=None):
    if limit is not None and len(icons) >= limit:
        return
    # DirEntry can reuse the file type returned by directory enumeration.
    # Symlinks and filesystems without d_type still perform a target lookup.
    try:
        with os.scandir(folder) as entries:
            candidates = []
            for entry in entries:
                # scandir names are single path components. Split the last
                # dot directly: a leading-only dot is not an extension,
                # while multiple leading dots still follow Path.suffix.
                stem, dot, suffix = entry.name.rpartition('.')
                rank = ICON_FORMAT_ORDER.get(dot + suffix.lower())
                if not stem or rank is None or stem in icons:
                    continue
                # Python versions differ on an all-dot prefix. Preserve the
                # running interpreter's Path semantics for that rare case.
                if not stem.strip('.') and not Path(entry.name).suffix:
                    continue
                if limit is not None and len(candidates) >= 20000:
                    raise ValueError("icon pack directory exceeds scan budget")
                candidates.append((rank, entry.name, stem, entry))
        candidates.sort(key=lambda item: (item[0], item[1]))
    except OSError:
        return
    for _, name, key, entry in candidates:
        if key in icons:
            continue
        try:
            if not is_icon_file(entry):
                continue
            url = (folder / name).as_uri()
        except (OSError, ValueError):
            continue
        icons[key] = url
        if limit is not None and len(icons) >= limit:
            return


def read_desktop_entry(desktop):
    """Read one desktop file, refusing FIFOs, devices and oversized entries."""
    return read_regular_text(desktop, DESKTOP_ENTRY_LIMIT)


def desktop_icon_names(desktop, *, absolute_only=False):
    """Cache all locale variants; DesktopEntries selects the active locale."""
    escapes = {"s": " ", "n": "\n", "t": "\t", "r": "\r", "\\": "\\"}
    content = read_desktop_entry(desktop)
    if content is None:
        return
    # Escapes cannot create a leading slash or the literal file:/// prefix.
    # On the shell catalogue path, most desktop files name a theme icon only.
    # Search possible absolute assignments in C before splitting all metadata.
    if absolute_only and "Icon[" not in content and not ABSOLUTE_ICON_ASSIGNMENT.search(content):
        return
    main = False
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if line.startswith("["):
            main = line == "[Desktop Entry]"
            continue
        if not main or line.startswith("#"):
            continue
        if not line.startswith("Icon"):
            continue
        key, separator, value = line.partition("=")
        if separator and re.fullmatch(r"Icon(?:\[[^\]]+\])?", key.strip()):
            value = value.strip()
            if absolute_only and not value.startswith(("/", "file:///")):
                continue
            yield re.sub(r"\\([sntr\\])", lambda match: escapes[match[1]], value) if "\\" in value else value


def desktop_files(folder):
    # A disappearing or unreadable subdirectory must not discard other apps.
    for parent, folders, files in os.walk(folder):
        folders.sort()
        for filename in sorted(files):
            if filename.endswith(".desktop"):
                yield Path(parent) / filename


def original_icons(environment=None):
    if environment is None:
        home, data = Path.home(), data_dirs()
    else:
        home, data = Path(environment.get("HOME") or Path.home()), data_dirs(environment)
    themes = [home / ".icons/hicolor", *(root / "icons/hicolor" for root in data)]
    themes = list(dict.fromkeys(themes))
    # A theme may span XDG roots. Its first readable index governs the layout
    # in all roots, including user overrides without their own index.theme.
    declared = next((layout for theme in themes if (layout := declared_dirs(theme)) is not None), None)
    icons = {}
    for theme in themes:
        for folder in icon_dirs(theme, declared):
            collect(folder, icons)
    for root in data:
        collect(root / "pixmaps", icons)
    # Direct Icon=/path and file:///path entries need their original paths
    # even outside XDG icon directories. Cache the local-file check as well.
    for root in data:
        for desktop in desktop_files(root / "applications"):
            try:
                for name in desktop_icon_names(desktop, absolute_only=True):
                    if name.startswith(("/", "file:///")) and name not in icons:
                        path = Path(unquote(urlsplit(name).path)) if name.startswith("file:///") else Path(name)
                        if path.is_file():
                            icons[name] = path.as_uri()
            except (OSError, UnicodeError, ValueError):
                continue
    return icons


# A shared profile may name an installed local pack, never a path, URI,
# command, or remote asset. The scanner only traverses XDG icon roots.
PACK_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\Z")
MAX_PACKS = 128
MAX_PACK_ANCESTORS = 16
MAX_PACK_DIRECTORIES = 256
MAX_PACK_ICONS = 4096
MAX_PACK_REPLY = 2 * 1024 * 1024


def pack_roots(environment=None):
    home = Path.home() if environment is None else Path(environment.get("HOME") or Path.home())
    data = data_dirs() if environment is None else data_dirs(environment)
    return list(dict.fromkeys(root for root in [home / ".icons", *(path / "icons" for path in data)]
                              if root.is_absolute()))


def first_theme_index(roots, name):
    for root in roots:
        index = theme_index(root / name)
        if index is not None:
            return index
    return None


def installed_packs(environment=None):
    roots = pack_roots(environment)
    candidates = set()
    for root in roots:
        try:
            with os.scandir(root) as entries:
                for entry in entries:
                    if len(candidates) >= 4096:
                        break
                    if PACK_NAME.fullmatch(entry.name) and entry.name != "hicolor":
                        try:
                            if entry.is_dir():
                                candidates.add(entry.name)
                        except OSError:
                            continue
        except OSError:
            continue
    result = []
    for name in sorted(candidates, key=lambda value: (value.casefold(), value)):
        index = first_theme_index(roots, name)
        if index is None:
            continue
        try:
            if index.getboolean("Icon Theme", "Hidden", fallback=False):
                continue
        except ValueError:
            continue
        result.append(name)
        if len(result) == MAX_PACKS:
            break
    return result


def named_pack(name, environment=None):
    """A bounded application-artwork subset of freedesktop icon lookup.

    Parent themes are traversed in their declared order, with cycle guards.
    hicolor/absolute artwork and the system theme are handled by the caller's
    existing fallback chain. User XDG roots retain precedence within a theme.
    """
    if not isinstance(name, str) or not PACK_NAME.fullmatch(name) or name == "hicolor":
        return None
    roots = pack_roots(environment)
    initial = first_theme_index(roots, name)
    if initial is None:
        return None
    seen, result = set(), {}

    def visit(current, index):
        if current in seen or current == "hicolor" or len(seen) >= MAX_PACK_ANCESTORS:
            return
        seen.add(current)
        if index is None:
            return
        directories = declared_dirs(None, index) or []
        if len(directories) > MAX_PACK_DIRECTORIES:
            raise ValueError("icon pack exceeds directory budget")
        for root in roots:
            for _, relative in directories:
                collect(root / current / relative, result, MAX_PACK_ICONS)
                if len(result) >= MAX_PACK_ICONS:
                    return
        parents = index.get("Icon Theme", "Inherits", fallback="").split(",")
        for parent in parents:
            parent = parent.strip()
            if len(seen) >= MAX_PACK_ANCESTORS or len(result) >= MAX_PACK_ICONS:
                break
            if PACK_NAME.fullmatch(parent) and parent not in seen and parent != "hicolor":
                visit(parent, first_theme_index(roots, parent))

    visit(name, initial)
    if len(json.dumps(result, ensure_ascii=True, separators=(",", ":"))) > MAX_PACK_REPLY:
        raise ValueError("icon pack exceeds reply budget")
    return result


if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) == 2 and args[0] == "--bridge-pack":
        try:
            pack = named_pack(args[1])
            value = {"ok": True, "theme": args[1], "value": pack} if pack is not None else {
                "ok": False, "theme": args[1], "error": "unavailable"}
        except (OSError, ValueError, configparser.Error):
            value = {"ok": False, "theme": args[1], "error": "pack-scan"}
    else:
        value = original_icons()
        if args == ["--bridge-catalogue"]:
            value = {"ok": True, "value": value, "themes": installed_packs()}
        elif args == ["--bridge-reply"]:
            value = {"ok": True, "value": value}
    print(json.dumps(value, ensure_ascii=True, separators=(",", ":")))
