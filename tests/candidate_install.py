# SPDX-License-Identifier: MIT
"""Disposable standalone install, real update and receipt-checked rollback."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DOC = "docs/STANDALONE.ko.md"
MARKER = b"\n<!-- candidate checkpoint fixture -->\n"
PERSONAL = "개인 문서.txt"
CALENDAR = "data/applications/org.marshmallow.calendar.desktop"
FILES = "data/applications/org.marshmallow.files.desktop"
PREFERENCES = ("mimeapps.list", "marshmallow-touch.json")

# Keep installer imports out of the interpreter loading installed native apps.
# Stage the normal standalone distribution without build artifacts. Only a doc
# differs: this tests a real update transaction, not cross-release migration.
STAGE = """
from pathlib import Path
import sys
import touch_session as session

home, bins, source = map(Path, sys.argv[1:])
layout = session.Layout(home / "data", home / "config", standalone=True)
layout.session_bin_dir = bins
payload = session.sources(layout, set())["bundle"]
for binary in ("marshmallow-compositor", "marshmallow-daemon"):
    del payload["companion-shell/bin/" + binary]
# The menu's icon fallbacks install beside the bundle, but a distribution has them.
from apps.native.native_package import menu_icons
for icon in menu_icons(session.SOURCE).values():
    payload[str(icon.relative_to(session.SOURCE))] = icon
session.copy_payload(payload, source)
print(layout.bundle.relative_to(home))
"""


def _require(ok, reason):
    if not ok:
        raise AssertionError(reason)


def _run(home, cwd, label, *args):
    env = {"HOME": str(home), "XDG_CONFIG_HOME": str(home / "config"),
           "XDG_DATA_HOME": str(home / "data"), "PATH": os.defpath,
           "LC_ALL": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1"}
    try:
        result = subprocess.run(
            [sys.executable, "-B", *args], cwd=cwd, env=env, timeout=90,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        raise AssertionError("installer unavailable: " + label) from None
    _require(result.returncode == 0, "installer failed: " + label)
    return result.stdout


def _recovery(home, action, *args):
    raw = _run(home, ROOT, action, "touch_session.py", action, "--standalone", *args)
    try:
        return json.loads(raw)
    except (ValueError, UnicodeError):
        raise AssertionError("invalid installer response") from None


def _check(home, bundle, restored):
    state = _recovery(home, "recovery-status")
    _require(state["journal"] == "none" and state["installation"] == "verified"
             and state["optionalDriftCount"] == 0, "installed files changed")
    _require(state["checkpoint"] == ("identical" if restored else "verified"),
             "unexpected checkpoint status")
    expected = (ROOT / DOC).read_bytes() + (MARKER if restored else b"")
    _require((bundle / DOC).read_bytes() == expected, "unexpected payload revision")
    _require((home / PERSONAL).read_bytes() == b"personal\n", "user document changed")
    for name, snapshot in ((CALENDAR, "personal-entry"), (FILES, "files-entry")):
        _require((home / name).read_bytes() == (home / snapshot).read_bytes(),
                 "launcher changed")


def install(home: Path, daemon: Path, compositor: Path) -> Path:
    """Use an empty temporary home. Return the installed, updated bundle."""
    _require(home.is_absolute() and home.is_dir() and not home.is_symlink()
             and not any(home.iterdir()), "expected empty disposable home")
    (home / PERSONAL).write_bytes(b"personal\n")
    with tempfile.TemporaryDirectory(dir=home) as directory:
        bins = Path(directory) / "bin"
        source = Path(directory) / "distribution"
        bins.mkdir()
        for name, path in (("marshmallow-daemon", daemon), ("marshmallow-compositor", compositor)):
            _require(path.is_file() and os.access(path, os.X_OK), "session binary unavailable")
            shutil.copy2(path, bins / name)
        relative = _run(home, ROOT, "stage", "-c", STAGE, home, bins, source)
        bundle = home / relative.decode().strip()
        _require(bundle.parent == home / "data/marshmallow-standalone", "wrong bundle root")
        (source / DOC).write_bytes((ROOT / DOC).read_bytes() + MARKER)
        flags = ["--standalone", "--session-bin-dir", bins, "--menu", "--apply"]
        _run(home, source, "install", "touch_session.py", "install", *flags)
        _require((bundle / DOC).read_bytes() == (source / DOC).read_bytes(), "initial install")
        calendar = home / CALENDAR
        calendar.write_bytes(calendar.read_bytes() + b"X-User-Choice=personal\n")
        (home / "personal-entry").write_bytes(calendar.read_bytes())
        files = (home / FILES).read_bytes()
        _require(("Path=" + str(bundle).replace(" ", r"\s") + "\n").encode() in files,
                 "Files launcher points elsewhere")
        (home / "files-entry").write_bytes(files)
        result = _recovery(home, "checkpoint", "--apply")
        _require(result["state"] == "created", "checkpoint not created")
        _run(home, ROOT, "update", "touch_session.py", "update", *flags)
    _check(home, bundle, restored=False)
    return bundle


def rollback(home: Path, bundle: Path) -> None:
    _check(home, bundle, restored=False)
    for name in PREFERENCES:
        prefs = (home / "profile/config" / name).read_bytes()
        _require(prefs, "empty session settings")
        (home / ("before-" + name)).write_bytes(prefs)
    preview = _recovery(home, "rollback")
    _require(preview["state"] == "ready", "nothing to roll back")
    result = _recovery(home, "rollback", "--apply", "--rollback-token", preview["token"])
    _require(result["state"] == "restored", "rollback did not run")
    for name in PREFERENCES:
        _require((home / "profile/config" / name).read_bytes() ==
                 (home / ("before-" + name)).read_bytes(), "rollback changed preferences")
    verify(home, bundle)


def verify(home: Path, bundle: Path) -> None:
    _check(home, bundle, restored=True)
    config = home / "profile/config"
    _require((config / "mimeapps.list").read_bytes() == (home / "before-mimeapps.list").read_bytes(),
             "file associations changed")
    # A normal shell login may normalize or add unrelated settings. Keep
    # the user's pinned apps, visibility and recording choices unchanged.
    before = json.loads((home / "before-marshmallow-touch.json").read_bytes())
    after = json.loads((config / "marshmallow-touch.json").read_bytes())
    for key in ("pinnedApps", "dockAutoHide", "recentAppsRecording"):
        _require(key in before and key in after and before[key] == after[key],
                 "session settings changed")
