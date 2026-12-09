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
        # Constructor and reload defaults describe the same effective inputs.
        prefs = dict(effective_preferences(), **prefs)
        projected = json.dumps(prefs, sort_keys=True, separators=(",", ":"), allow_nan=False)
        palette = "dark-palettes.json" if prefs.get("dark", False) else "palettes.json"
        stamps = []
        for name in ("design.json", palette):
            info = (Path(source_root) / name).stat()
            stamps.append((info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns))
    except (OSError, TypeError, ValueError, RecursionError):
        return None
    return projected, battery, font_family, tuple(stamps)


def effective_preferences(flavour="Strawberry", dark=False, radius=None, reduced_motion=False,
                          motion_settings=None, appearance_settings=None):
    """Canonicalize only the inputs accepted by AppHost's initial snapshot."""
    return dict(flavour=flavour, dark=dark, radius=radius, reduced_motion=reduced_motion,
                motion_settings=motion_settings or {}, appearance_settings=appearance_settings or {})


def initial_snapshot(prefs, battery, font_family, source_root, build):
    """Seed the reload key only for a complete, stable initial resolution."""
    before = snapshot_key(prefs, battery, font_family(), source_root)
    theme = build()
    # A partial/fallback JS resolution must still get the historical retry.
    settings = dict(prefs.get("motion_settings", {}),
                    reducedMotion=prefs.get("reduced_motion", False))
    expected_palette = "shared" if prefs.get("appearance_settings") else "native"
    if (before is None or theme.get("paletteSource") != expected_palette
            or theme.get("motionAvailable") is not True
            or theme.get("pageMotionSettings") != settings):
        return theme, None
    after = snapshot_key(prefs, battery, font_family(), source_root)
    return theme, before if before == after else None
