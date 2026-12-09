"""Identity of the inputs that can change a native theme snapshot."""
import json
from pathlib import Path


def snapshot_key(prefs, battery, font_family, source_root):
    """Return a stable, private-data-free key for an already projected preference map.

    Include external inputs so a minute tick still updates scheduled brightness,
    battery quality, system fonts and replaced palette/design files. Failed reads
    or unsupported values disable the fast path rather than retaining stale UI.
    """
    try:
        projected = json.dumps(prefs, sort_keys=True, separators=(",", ":"), allow_nan=False)
        palette = "dark-palettes.json" if prefs.get("dark", False) else "palettes.json"
        stamps = []
        for name in ("design.json", palette):
            info = (Path(source_root) / name).stat()
            stamps.append((info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns))
    except (OSError, TypeError, ValueError, RecursionError):
        return None
    return projected, battery, font_family, tuple(stamps)
