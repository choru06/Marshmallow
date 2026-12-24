#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise native startup helpers in disposable supervised sessions, including headless Wayland."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

from test_folder_activation import DAEMON, RECORDER, ROOT, SERVICE

sys.path.insert(0, str(ROOT / "companion-shell/standalone"))
from session_profile import generate
from session_supervisor import run_session


# GIO belongs to the distribution Python, Qt to the CI venv. Start the
# window from the activated service, never from the shell with its display.
WAYLAND_SERVICE = """import json, os, subprocess, sys
from pathlib import Path
from gi.repository import Gio

def activate(app):
    keys = ("DISPLAY", "WAYLAND_SOCKET", "XDG_ACTIVATION_TOKEN", "DESKTOP_STARTUP_ID",
            "MARSHMALLOW_PRIVATE_STARTUP_BUS", "MARSHMALLOW_SESSION_CONTROL")
    with (Path.home() / "events").open("a") as log:
        print(json.dumps(["Activate", app.get_application_id(), os.getenv("WAYLAND_DISPLAY"),
                          [key for key in keys if key in os.environ]]), file=log)
    subprocess.run([sys.argv[2], "-B", str(Path.home() / "window.py")], check=True, timeout=6)

app = Gio.Application(application_id=sys.argv[1])
app.connect("activate", activate)
sys.exit(app.run([sys.argv[0], "--gapplication-service"]))
"""

WINDOW = """import json
from pathlib import Path
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

app = QApplication([])
window = QLabel("Startup activation")
window.show()
exposed = QTest.qWaitForWindowExposed(window.windowHandle(), 3000)
with (Path.home() / "events").open("a") as log:
    print(json.dumps(["Window", app.platformName(), exposed]), file=log)
"""


class StartupActivationTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(DAEMON.is_file(), f"Build marshmallow-daemon or set MARSHMALLOW_DAEMON: {DAEMON}")
        temp = tempfile.TemporaryDirectory(prefix="mm-startup-")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        tools = self.home / "bin"
        for folder in (tools, self.home / "config", self.home / "runtime"):
            folder.mkdir(mode=0o700)
        (tools / "gio").symlink_to("/usr/bin/gio")
        recorder = tools / "record"
        recorder.write_text(RECORDER)
        recorder.chmod(0o700)
        self.env = {
            "HOME": str(self.home), "PATH": str(tools), "LANG": "C.UTF-8",
            "XDG_RUNTIME_DIR": str(self.home / "runtime"), "XDG_CONFIG_HOME": str(self.home / "config"),
            "XDG_CONFIG_DIRS": str(self.home / "defaults"),
            "XDG_DATA_HOME": str(self.home / "data"), "XDG_DATA_DIRS": str(self.home / "share"),
            "XDG_CURRENT_DESKTOP": "marshmallow", "XDG_SESSION_TYPE": "wayland",
            "MARSHMALLOW_STANDALONE": "1", "MARSHMALLOW_STARTUP_APPS": "1",
            "DBUS_SYSTEM_BUS_ADDRESS": "disabled:", "GIO_USE_VFS": "local",
        }

    def login(self, *requests, published=True):
        # Each helper is a fresh process; requests in this block share one
        # actual supervisor endpoint and a private bus, not a fake readiness flag.
        replies = self.home / "replies"
        replies.write_text("")
        # The generated shell.sh sets this once its own bus accepted the display.
        display = ('export WAYLAND_DISPLAY=wayland-fixture\n'
                   'export MARSHMALLOW_BUS_DISPLAY="wayland-fixture@$DBUS_SESSION_BUS_ADDRESS"\n') if published else (
                   'export WAYLAND_DISPLAY=wayland-fixture MARSHMALLOW_BUS_DISPLAY=wayland-fixture@unix:path=/other\n')
        script = display + "\n".join(shlex.join([str(DAEMON), "--helper", *args]) + ' >> "$HOME/replies"'
                           for args in requests)
        command = ["/usr/bin/dbus-run-session", "--dbus-daemon=/usr/bin/dbus-daemon", "--",
                   "/usr/bin/timeout", "60", "/bin/sh", "-ec", script]
        result = run_session(command, self.env["XDG_RUNTIME_DIR"], self.env)
        self.assertEqual(result, (0, False), replies.read_text())
        rows = [json.loads(row) for row in replies.read_text().splitlines()]
        self.assertEqual(len(rows), len(requests))
        for row in rows:
            self.assertTrue(row["ok"], row)
        return [row["value"] for row in rows]

    def test_private_bus_and_exec_once_per_managed_login(self):
        mixed = "org.example.Mallow-Mixed"
        only = "org.example.MallowOnly"
        absent = "org.example.MallowAbsent"
        service = self.home / "service.py"
        service.write_text(SERVICE)
        services = self.home / "data/dbus-1/services"
        services.mkdir(parents=True)
        for name in (mixed, only):
            (services / f"{name}.service").write_text(
                f"[D-BUS Service]\nName={name}\nExec=/usr/bin/python3 -B {shlex.quote(str(service))} {name}\n")

        bus = "DBusActivatable=true\n"
        entries = {
            f"vendor/{mixed}": bus + "Exec=record mixed-fallback\n",
            only: bus,
            f"alias/{only}": bus,
            absent: bus + "Exec=record missing-fallback\n",
            "plain": "Exec=record plain %U\n",
        }
        ids = []
        edits = []
        for relative, fields in entries.items():
            path = self.home / "data/applications" / (relative + ".desktop")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("[Desktop Entry]\nType=Application\nName=Startup fixture\n" + fields)
            desktop_id = relative.replace("/", "-") + ".desktop"
            edits.append(["startup-apps", "add", desktop_id, json.dumps(ids)])
            ids.append(desktop_id)

        run = ["startup-apps-run"]
        again = {"alreadyStarted": True, "failed": []}
        # Configure through the same helpers as Settings; changes start next login.
        first, catalog, *updates, restart = self.login(run, ["startup-apps"], *edits, run)
        self.assertEqual(first, {"alreadyStarted": False, "failed": []})
        self.assertCountEqual([app["id"] for app in catalog["apps"]], ids)
        self.assertEqual([app["id"] for app in updates[-1]["selected"] if app["available"]], ids)
        self.assertEqual(restart, again)
        events = self.home / "events"
        self.assertFalse(events.exists())

        # Simulate a shell restart by repeating its startup request in this login.
        started, restart = self.login(run, run)
        self.assertEqual(started, {"alreadyStarted": False, "failed": [absent + ".desktop"]})
        self.assertEqual(restart, again)
        # gio may return before its child records argv. Check actual delivery,
        # including absence of fallback Exec and duplicate alias/restart calls.
        expected = [["Activate", mixed], ["Activate", only], ["record", "plain"]]
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if events.exists() and events.read_bytes().count(b"\n") >= len(expected):
                break
            time.sleep(.02)
        time.sleep(.25)
        self.assertTrue(events.exists(), "no application received a startup request")
        self.assertCountEqual([json.loads(row) for row in events.read_text().splitlines()], expected)

    def test_inherited_bus_without_the_display_runs_the_apps_own_command_once(self):
        mixed, only = "org.example.MallowMixed", "org.example.MallowOnly"
        service = self.home / "service.py"
        service.write_text(SERVICE)
        services = self.home / "data/dbus-1/services"
        services.mkdir(parents=True)
        applications = self.home / "data/applications"
        applications.mkdir(parents=True)
        for name, fields in ((mixed, "Exec=record mixed\n"), (only, "")):
            (services / f"{name}.service").write_text(
                f"[D-BUS Service]\nName={name}\nExec=/usr/bin/python3 -B {shlex.quote(str(service))} {name}\n")
            (applications / f"{name}.desktop").write_text(
                "[Desktop Entry]\nType=Application\nName=Startup fixture\nDBusActivatable=true\n" + fields)
        selected = self.home / "config/marshmallow-startup-apps.json"
        selected.write_text(json.dumps([mixed + ".desktop", only + ".desktop"]))
        selected.chmod(0o600)
        run = ["startup-apps-run"]
        started, restart = self.login(run, run, published=False)
        self.assertEqual((started, restart["alreadyStarted"]), ({"alreadyStarted": False, "failed": []}, True))
        events, expected = self.home / "events", [["record", "mixed"], ["Activate", only]]
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and not (events.exists() and events.read_bytes().count(b"\n") >= 2):
            time.sleep(.02)
        time.sleep(.25)
        self.assertCountEqual([json.loads(row) for row in events.read_text().splitlines()], expected)

    def test_generated_private_login_exposes_activated_window_on_its_own_display(self):
        compositor = Path(os.environ.get("MARSHMALLOW_COMPOSITOR_BIN")
                          or ROOT / "compositor/target/debug/marshmallow-compositor").resolve()
        self.assertTrue(compositor.is_file(), f"Build marshmallow-compositor: {compositor}")
        qt = os.environ.get("MARSHMALLOW_QT_PYTHON") or sys.executable
        tools = self.home / "bin"
        for tool in ("id", "python3", "busctl", "dbus-run-session", "dbus-daemon", "dirname"):
            (tools / tool).symlink_to("/usr/bin/" + tool)
        (tools / "qs").symlink_to("/usr/bin/true")

        # Preserve the generated --spawn command, never request a real seat,
        # input device or DRM output. A nondefault socket rules out wayland-0.
        wrapper = tools / "marshmallow-compositor"
        wrapper.write_text("""#!/bin/sh
set -eu
while [ "$1" != --spawn ]; do shift; done
[ "$#" = 2 ]
exec """ + shlex.quote(str(compositor)) + """ --backend headless --no-autostart \\
    --socket wayland-startup --exit-after 12 "$@"
""")
        wrapper.chmod(0o700)

        # Exercise the real supervisor, generated shell and startup guard.
        # Stand in only for the final UI that requests the Rust helper.
        standalone = self.home / "companion-shell/standalone"
        standalone.mkdir(parents=True)
        for script in ("session_supervisor.py", "gesture.sh", "start.sh", "session_start_guard.py"):
            shutil.copy(ROOT / "companion-shell/standalone" / script, standalone)
        (standalone.parent / "start.sh").write_text("""#!/bin/sh
set -eu
[ "$1" = --run ]
[ -z "${MARSHMALLOW_PRIVATE_STARTUP_BUS+x}" ]
exec "$MARSHMALLOW_DAEMON" --helper startup-apps-run > "$HOME/reply"
""")
        profile = generate("marshmallow", self.home / "profile", self.home,
                           session_bus="private", startup_apps=True)
        name = "org.example.MallowWindow"
        selected = profile / "config/marshmallow-startup-apps.json"
        selected.write_text(json.dumps([name + ".desktop"]))
        selected.chmod(0o600)
        desktop = self.home / f"data/applications/{name}.desktop"
        desktop.parent.mkdir(parents=True)
        desktop.write_text("[Desktop Entry]\nType=Application\nName=Window\nDBusActivatable=true\n")
        (self.home / "window.py").write_text(WINDOW)
        service = self.home / "service.py"
        service.write_text(WAYLAND_SERVICE)
        entry = self.home / f"data/dbus-1/services/{name}.service"
        entry.parent.mkdir(parents=True)
        command = shlex.join(["/usr/bin/python3", "-B", str(service), name, qt])
        entry.write_text(f"[D-BUS Service]\nName={name}\nExec={command}\n")

        env = dict(self.env, MARSHMALLOW_DAEMON=str(DAEMON), QT_QPA_PLATFORM="wayland",
                   WAYLAND_SOCKET="", XDG_ACTIVATION_TOKEN="stale", DESKTOP_STARTUP_ID="stale")
        for key in ("MARSHMALLOW_STANDALONE", "MARSHMALLOW_STARTUP_APPS", "XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP"):
            del env[key]
        result = subprocess.run([profile / "login.sh"], cwd=self.home, env=env,
                                capture_output=True, text=True, timeout=25)
        details = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, details)
        reply, events = self.home / "reply", self.home / "events"
        self.assertTrue(reply.is_file() and events.is_file(), details)
        self.assertEqual(json.loads(reply.read_text())["value"], {"alreadyStarted": False, "failed": []}, details)
        self.assertEqual([json.loads(row) for row in events.read_text().splitlines()],
                         [["Activate", name, "wayland-startup", []], ["Window", "wayland", True]], details)


if __name__ == "__main__":
    unittest.main()
