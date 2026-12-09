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
        # The constructor and live reload use the same defaults when a
        # projected field is absent. Canonicalize only that distinction.
        prefs = dict({"flavour": "Strawberry", "dark": False, "radius": None,
                      "reduced_motion": False, "motion_settings": {},
                      "appearance_settings": {}}, **prefs)
        projected = json.dumps(prefs, sort_keys=True, separators=(",", ":"), allow_nan=False)
        palette = "dark-palettes.json" if prefs.get("dark", False) else "palettes.json"
        stamps = []
        for name in ("design.json", palette):
            info = (Path(source_root) / name).stat()
            stamps.append((info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns))
    except (OSError, TypeError, ValueError, RecursionError):
        return None
    return projected, battery, font_family, tuple(stamps)


def prime_snapshot(prefs, battery, font_family, source_root, build):
    """Build once; seed the reload key only for a complete, stable snapshot."""
    before = snapshot_key(prefs, battery, font_family(), source_root)
    theme = build()
    # Do not suppress the initial reload's retry after a resolver failure.
    settings = dict(prefs.get("motion_settings", {}),
                    reducedMotion=prefs.get("reduced_motion", False))
    expected_palette = "shared" if prefs.get("appearance_settings") else "native"
    if (before is None or theme.get("paletteSource") != expected_palette
            or theme.get("motionAvailable") is not True
            or theme.get("pageMotionSettings") != settings):
        return theme, None
    after = snapshot_key(prefs, battery, font_family(), source_root)
    return theme, before if before == after else None
