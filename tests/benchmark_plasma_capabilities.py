#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Alternate actual Plasma capability helpers against isolated fake busctl.

A fixture for subprocess scheduling and result parity, not a real KWin session.
"""
import argparse
import importlib.util
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch


def load(path, name, fixture):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.SHELL_DIR = fixture
    return module


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--samples", type=int, default=101)
    args = parser.parse_args()
    if not 100 <= args.samples <= 1000:
        parser.error("samples must be 100–1000")
    with tempfile.TemporaryDirectory(prefix="mm-plasma-capability-") as directory:
        root = Path(directory)
        bindir = root / "bin"
        bindir.mkdir()
        for rel in ("NotificationAction.qml", "notification-center/NotificationCenter.qml",
                    "ClockWindowState.qml", "window-state/ActiveWindowState.qml",
                    "PairingPanel.qml", "pairing/backend/pairctl.py", "pairing/backend/windowpair.js",
                    "share/applications/kcm_kscreen.desktop",
                    "share/dbus-1/services/org.kde.LogoutPrompt.service",
                    "modules/dbus.py", "modules/gi.py"):
            file = root / rel
            file.parent.mkdir(parents=True, exist_ok=True)
            file.touch()
        for tool in ("systemsettings", "loginctl", "spectacle"):
            executable = bindir / tool
            executable.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            executable.chmod(0o755)
        bus = bindir / "busctl"
        bus.write_text("""#!/bin/sh
/bin/sleep "\${FIXTURE_DELAY:-0.02}"
case "$*" in
 *shortcutNames*) printf '%s\\n' '{"data":[["Overview","Show Desktop","Grid View"]]}' ;;
 *introspect*) printf '%s\\n' '.loadScript .unloadScript' ;;
 *) exit 1 ;;
esac
""".replace(r"\$", "$"), encoding="utf-8")
        bus.chmod(0o755)
        variants = [load(getattr(args, name), name, root) for name in ("baseline", "candidate")]
        env = dict(PATH=str(bindir), XDG_DATA_DIRS=f"relative:{root}/share",
                   WAYLAND_DISPLAY="fixture", DBUS_SESSION_BUS_ADDRESS="fixture", LANG="C")
        sys.path.insert(0, str(root / "modules"))
        output = {}
        try:
            with patch.dict(os.environ, env, clear=True):
                for delay in ("0", "0.02"):
                    os.environ["FIXTURE_DELAY"] = delay
                    expected = variants[0].capabilities()
                    assert expected["pairing"] is True
                    assert expected == variants[1].capabilities()
                    for _ in range(3):
                        for module in variants:
                            assert module.capabilities() == expected
                    times = [[], []]
                    for i in range(args.samples):
                        for j in (i % 2, 1 - i % 2):
                            start = time.perf_counter_ns()
                            actual = variants[j].capabilities()
                            times[j].append((time.perf_counter_ns() - start) / 1e6)
                            if actual != expected:
                                raise RuntimeError("capability response changed")
                    def summary(raw):
                        ordered = sorted(raw)
                        return dict(samples_ms=raw, **{
                            f"p{p}": ordered[math.ceil(len(raw) * p / 100) - 1]
                            for p in (50, 95, 99)})
                    output[delay] = dict(zip(("baseline", "candidate"), map(summary, times)))
        finally:
            sys.path.remove(str(root / "modules"))
        print(json.dumps({"scope": __doc__, "python": sys.version, "results": output}, indent=2))


if __name__ == "__main__":
    main()
