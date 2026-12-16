# SPDX-License-Identifier: MIT
"""Drive installed menu and dock delegates on an existing private login.

The normal shell keeps serving its own IPC. A second, short-lived Quickshell
entry point imports that install's components, without injecting handlers into
the managed shell or modifying any installed files.
"""
from collections import Counter
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile


APP_ID = "org.example.MallowDock"
FALLBACK = "candidate-exec-fallback"
STAGES = ("MENU", "DECOY", "REFOCUSED", "CLOSED")
MARKER = re.compile(r"(?:^|\s)qml: MM_CANDIDATE_(MENU|DECOY|REFOCUSED|CLOSED)$")


def prepare(home: Path, bundle: Path):
    """Register a disposable viewer before dbus-run-session starts."""
    tools = home / "bin"
    tools.mkdir(exist_ok=True)
    fallback = tools / FALLBACK
    fallback.write_text('#!/bin/sh\necho Exec >> "$HOME/fallback-used"\n')
    fallback.chmod(0o700)
    desktop = home / f"data/applications/{APP_ID}.desktop"
    desktop.parent.mkdir(parents=True, exist_ok=True)
    desktop.write_text("[Desktop Entry]\nType=Application\nName=Mallow Dock Target\n"
                       f"DBusActivatable=true\nExec={FALLBACK}\n")
    client = home / "dock_activation_client.py"
    shutil.copyfile(Path(__file__).with_name(client.name), client)
    entry = home / f"data/dbus-1/services/{APP_ID}.service"
    entry.parent.mkdir(parents=True, exist_ok=True)
    command = shlex.join(["/usr/bin/python3", "-B", str(client), "--service"])
    entry.write_text(f"[D-BUS Service]\nName={APP_ID}\nExec={command}\n")
    prefs = home / "profile/config/marshmallow-touch.json"
    prefs.parent.mkdir(parents=True, exist_ok=True)
    settings = json.loads(prefs.read_text()) if prefs.exists() else {}
    settings.update(schemaVersion=5, dockAutoHide=False, pinnedApps=[APP_ID],
                    recentAppsRecording=False, startHintShown=True, weatherEnabled=False)
    prefs.write_text(json.dumps(settings))


def _driver(base, bundle):
    # Both directory imports and Quickshell.shellPath() must resolve to the
    # installed payload (including ../apps/lab), even on the recovered login.
    shell = base / "companion-shell"
    shell.mkdir()
    for resource in (bundle / "companion-shell").iterdir():
        (shell / resource.name).symlink_to(resource)
    for name in ("apps", "source", "typography"):
        (base / name).symlink_to(bundle / name)
    name = "candidate_launch.qml"
    target = shell / name
    if target.is_symlink() or target.exists():
        raise AssertionError("unexpected installed test driver")
    shutil.copyfile(Path(__file__).with_name(name), target)
    return target


def run(home: Path, bundle: Path):
    """Check one cold activation, one refocus and no second or fallback launch."""
    events = home / "events"
    fallback = home / "fallback-used"
    if (events.exists() or fallback.exists() or Path.home() != home
            or os.getenv("XDG_CONFIG_HOME") != str(home / "profile/config")
            or os.getenv("XDG_DATA_HOME") != str(home / "data")):
        raise AssertionError("candidate menu did not start cold in the installed profile")

    with tempfile.TemporaryDirectory(prefix="driver-", dir=home) as private:
        driver = _driver(Path(private), bundle)
        daemon = bundle / "companion-shell/bin/marshmallow-daemon"
        if not daemon.is_file():
            raise AssertionError("installed window monitor unavailable")
        env = dict(os.environ, MARSHMALLOW_DAEMON=str(daemon), MARSHMALLOW_COMPOSITOR="marshmallow",
                   MARSHMALLOW_STANDALONE="1")
        result = subprocess.run(["qs", "--no-color", "--path", driver], cwd=home, env=env,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=25)
        lines = result.stdout.decode(errors="replace").splitlines()
        marked = tuple(match[1] for line in lines if (match := MARKER.search(line.strip())))
        if result.returncode or marked != STAGES or b"MM_CANDIDATE_FAIL" in result.stdout:
            # Only report fixed fixture stages. Native logs can contain paths.
            raise AssertionError("candidate menu/dock stages: " + "/".join(marked))

    if fallback.exists() or not events.is_file():
        raise AssertionError("missing D-Bus receipt or unexpected Exec fallback")
    rows = events.read_text().splitlines()
    if rows[:1] != ['"Activate"'] or Counter(rows[1:]) != {'"Window"': 1, '"Decoy"': 1}:
        raise AssertionError("expected one activation and two exposed Wayland clients")
    # No stale marker may satisfy the same probe on a fresh login.
    events.replace(home / "last-launch-events")
