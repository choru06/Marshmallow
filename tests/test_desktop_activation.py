#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise the app-menu helper with real GIO and an isolated session bus."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = {"org.example.MallowActivation": "/bin/false",
            "org.example.MallowActivationOnly": ""}


def check_activation():
    for app_id, raw in FIXTURES.items():
        request = {"op": "launch-desktop", "appId": app_id, "terminal": False, "dbus": True,
                   "execFingerprint": hashlib.md5(raw.encode(), usedforsecurity=False).hexdigest()}
        result = subprocess.run([sys.executable, "-B", str(ROOT / "apps/lab/cli.py"),
                                 "--request", json.dumps(request)], cwd=ROOT, capture_output=True,
                                text=True, timeout=10)
        if result.returncode != 0 or json.loads(result.stdout) != {"ok": True}:
            raise AssertionError(result.stdout + result.stderr)
        marker = Path.home() / (app_id + ".activated")
        deadline = time.monotonic() + 3
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        if not marker.exists() or marker.read_text() != "Activate":
            raise AssertionError(f"No activation arrived for {app_id}")


class DesktopActivationTests(unittest.TestCase):
    def test_fallback_exec_and_no_exec_both_activate(self):
        with tempfile.TemporaryDirectory(prefix="mallow-dbus-") as directory:
            home = Path(directory)
            applications = home / "data/applications"
            services = home / "data/dbus-1/services"
            runtime = home / "runtime"
            applications.mkdir(parents=True)
            services.mkdir(parents=True)
            runtime.mkdir(mode=0o700)
            service_script = home / "fixture.py"
            service_script.write_text("""import sys
from pathlib import Path
from gi.repository import Gio

app_id = sys.argv[1]
app = Gio.Application(application_id=app_id)
def on_activate(app):
    marker = Path.home() / (app_id + ".activated")
    if marker.exists():
        marker.write_text("Duplicate")
    else:
        marker.write_text("Activate")
app.connect("activate", on_activate)
app.run([sys.argv[0], "--gapplication-service"])
""")
            for app_id, raw in FIXTURES.items():
                (services / (app_id + ".service")).write_text(
                    f"[D-BUS Service]\nName={app_id}\nExec=/usr/bin/python3 {service_script} {app_id}\n")
                entry = "[Desktop Entry]\nType=Application\nName=Activation fixture\nDBusActivatable=true\n"
                (applications / (app_id + ".desktop")).write_text(entry + (f"Exec={raw}\n" if raw else ""))
            env = {"HOME": str(home), "PATH": os.defpath, "LANG": "C.UTF-8",
                   "XDG_DATA_HOME": str(home / "data"), "XDG_DATA_DIRS": str(home / "empty"),
                   "XDG_CACHE_HOME": str(home / "cache"), "XDG_RUNTIME_DIR": str(runtime),
                   "XDG_CURRENT_DESKTOP": "marshmallow", "GIO_USE_VFS": "local"}
            result = subprocess.run(["dbus-run-session", "--", sys.executable, "-B", __file__, "--inside-session"],
                                    env=env, cwd=ROOT, capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    if sys.argv[1:] == ["--inside-session"]:
        check_activation()
    else:
        unittest.main()
