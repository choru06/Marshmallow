#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise native startup helpers in disposable supervised sessions, without a GUI."""
import json
from pathlib import Path
import shlex
import sys
import tempfile
import time
import unittest

from test_folder_activation import DAEMON, RECORDER, ROOT, SERVICE

sys.path.insert(0, str(ROOT / "companion-shell/standalone"))
from session_supervisor import run_session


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

    def login(self, *requests):
        # Each helper is a fresh process; requests in this block share one
        # actual supervisor endpoint and a private bus, not a fake readiness flag.
        replies = self.home / "replies"
        replies.write_text("")
        script = "\n".join(shlex.join([str(DAEMON), "--helper", *args]) + ' >> "$HOME/replies"'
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


if __name__ == "__main__":
    unittest.main()
