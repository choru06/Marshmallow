# SPDX-License-Identifier: MIT
"""Read installed desktop entries without changing or executing them."""
from pathlib import Path
from urllib.parse import unquote, urlsplit
import importlib.util
import os
import re
import shutil

from .file_io import read_regular

ROOT = Path(__file__).resolve().parents[2]
APP_ID = re.compile(r"[A-Za-z0-9_.-]{1,200}\Z")
MAX_DESKTOP_BYTES = 128 * 1024


def xdg_path(env, key, fallback):
    value = Path(env.get(key) or fallback)
    return value if value.is_absolute() else Path(fallback)


def data_dirs(environment=None):
    env = os.environ if environment is None else environment
    home = Path(env.get("HOME") or Path.home())
    data = xdg_path(env, "XDG_DATA_HOME", home / ".local/share")
    system = env.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    return list(dict.fromkeys(path for path in [data, *(Path(p) for p in system.split(":")),
        data / "flatpak/exports/share", home / ".local/share/flatpak/exports/share",
        Path("/var/lib/flatpak/exports/share")] if path.is_absolute()))


def decode_string(value):
    """Desktop string escaping, not shell escaping (Exec is left raw)."""
    return re.sub(r"\\([sntr\\])", lambda m: {"s": " ", "n": "\n", "t": "\t", "r": "\r", "\\": "\\"}[m[1]], value)


def localized(keys, key, env):
    language = env.get("LC_ALL") or env.get("LC_MESSAGES") or env.get("LANG") or ""
    # The modifier follows the optional encoding: sr_RS.UTF-8@latin.
    encoded, _, modifier = language.partition("@")
    country = encoded.split(".", 1)[0]
    locale = country + ("@" + modifier if modifier else "")
    base = country.split("_")[0]
    variants = [locale, country, base + ("@" + modifier if modifier else ""), base]
    for variant in dict.fromkeys(variants):
        if variant and key + "[" + variant + "]" in keys:
            return decode_string(keys[key + "[" + variant + "]"])
    return decode_string(keys.get(key, ""))


def desktop_entry_keys(text):
    """The [Desktop Entry] group with Desktop Entry semantics, not INI semantics.

    KConfig and GLib accept a repeated key (the last one wins) and have no
    continuation lines, so generated Wine/Steam/AppImage entries stay readable.
    Returns None when the group is missing."""
    keys, group, found = {}, None, False
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            group = line[1:-1]
            found = found or group == "Desktop Entry"
            continue
        if group != "Desktop Entry":
            continue
        key, separator, value = line.partition("=")
        if separator and key.strip():
            keys[key.strip()] = value.strip()
    return keys if found else None


def read_desktop(path, app_id, env):
    if not APP_ID.fullmatch(app_id):
        return None
    keys = desktop_entry_keys(read_regular(path, MAX_DESKTOP_BYTES, follow_symlinks=True).decode("utf-8"))
    if keys is None:
        return None
    if keys.get("Type") != "Application" or keys.get("Hidden", "false").lower() == "true" \
            or keys.get("NoDisplay", "false").lower() == "true":
        return None
    desktops = set((env.get("XDG_CURRENT_DESKTOP") or "").split(":")) - {""}
    only = set(keys.get("OnlyShowIn", "").split(";")) - {""}
    excluded = set(keys.get("NotShowIn", "").split(";")) - {""}
    if (only and not desktops.intersection(only)) or desktops.intersection(excluded):
        return None
    check = decode_string(keys.get("TryExec", ""))
    if check and not shutil.which(check, path=env.get("PATH", os.defpath)):
        return None
    name = localized(keys, "Name", env).strip()
    if not name or len(name) > 256 or "\x00" in name:
        return None
    # Raw keys let the launch adapter apply the two Exec escaping layers once.
    return {**keys, "id": app_id, "name": name, "genericName": localized(keys, "GenericName", env)[:256],
            "icon": decode_string(keys.get("Icon", "")), "desktopFile": str(path.resolve()),
            "Path": decode_string(keys.get("Path", "")), "rawExec": keys.get("Exec", ""), "keys": keys}


def applications(environment=None):
    env = os.environ if environment is None else environment
    entries, seen = {}, set()
    for root in data_dirs(env):
        directory = root / "applications"
        try:
            paths = sorted(directory.rglob("*.desktop"))
        except OSError:
            continue
        for path in paths:
            identifier = str(path.relative_to(directory)).replace(os.sep, "-")[:-8]
            if identifier in seen:
                continue
            # A hidden or malformed higher-priority entry must not reveal the
            # lower-priority system app it intentionally shadows.
            seen.add(identifier)
            try:
                entry = read_desktop(path, identifier, env)
            except (OSError, UnicodeError, ValueError):
                continue
            if entry is not None:
                entries[identifier] = entry
    return entries


def original_icons(environment=None):
    module_path = ROOT / "companion-shell/app-icons/originals.py"
    spec = importlib.util.spec_from_file_location("marshmallow_original_icons", module_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.original_icons(environment)


def icon_file(entry, icons):
    name = entry.get("icon", "")
    candidate = icons.get(name) or icons.get(re.sub(r"\.(?:svgz?|png|xpm)$", "", name, flags=re.I))
    if not candidate and name.startswith(("/", "file:///")):
        candidate = name
    if not candidate:
        return None
    try:
        if candidate.startswith("file:"):
            url = urlsplit(candidate)
            if url.scheme != "file" or url.netloc not in ("", "localhost") or url.query or url.fragment:
                return None
            candidate = unquote(url.path)
        path = Path(candidate)
        return path.resolve() if path.is_absolute() and path.is_file() else None
    except (OSError, ValueError, RuntimeError):
        # Invalid URLs, embedded NULs and symlink loops are unavailable icons.
        return None
