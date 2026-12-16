#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""One explicit file handoff through the built Rust daemon, in a private XDG profile."""
import json
from pathlib import Path
import shlex
import subprocess
import tempfile
import time
import unittest

from test_default_apps import READ_DEFAULTS
from test_folder_activation import DAEMON, RECORDER, SERVICE

DEFAULT = "org.example.Original.desktop"
OTHER = "org.example.Other.desktop"
BUS = "org.example.MallowPictures"
ACTIVATABLE = BUS + ".desktop"


class OpenWithTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(DAEMON.is_file(), "Build marshmallow-daemon first")
        temp = tempfile.TemporaryDirectory(prefix="mallow-open-with-")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.events = self.home / "events"
        config, data = self.home / "config", self.home / "data"
        tools, runtime = self.home / "bin", self.home / "run"
        self.apps = data / "applications"
        for path in (config, self.apps, tools, runtime, data / "mime"):
            path.mkdir(mode=0o700, parents=True)
        # Do not resolve a user's application or use an existing session bus.
        self.env = {
            "HOME": str(self.home), "LANG": "C.UTF-8", "PATH": str(tools),
            "XDG_CONFIG_HOME": str(config), "XDG_CONFIG_DIRS": str(self.home / "etc"),
            "XDG_DATA_HOME": str(data), "XDG_DATA_DIRS": str(self.home / "share"),
            "XDG_RUNTIME_DIR": str(runtime), "XDG_CURRENT_DESKTOP": "Marshmallow",
            "GIO_USE_VFS": "local", "DBUS_SESSION_BUS_ADDRESS": "disabled:",
        }
        for command in ("gio", "gapplication"):
            (tools / command).symlink_to("/usr/bin/" + command)
        recorder = tools / "record"
        recorder.write_text(RECORDER)
        recorder.chmod(0o700)
        (data / "mime/globs2").write_text("50:image/png:*.png\n50:image/gif:*.gif\n")
        self.png = self.home / "사진 한 장 #1.png"
        self.gif = self.home / "움직이는 그림.gif"
        self.png.write_bytes(b"\x89PNG\r\n\x1a\n")
        self.gif.write_bytes(b"GIF89a")
        # Same display name on purpose: only the desktop ID selects the recipient.
        entries = {DEFAULT: ("image/png", "image/gif"), OTHER: ("image/png",),
                   ACTIVATABLE: ("image/gif",)}
        for app, types in entries.items():
            (self.apps / app).write_text(
                "[Desktop Entry]\nType=Application\nName=Viewer\n"
                f"Exec=record {app} %f\nMimeType={';'.join(types)};\n"
                + ("DBusActivatable=true\n" if app == ACTIVATABLE else ""))
        (self.apps / "mimeinfo.cache").write_text(
            f"[MIME Cache]\nimage/png={DEFAULT};{OTHER};\nimage/gif={DEFAULT};{ACTIVATABLE};\n")
        self.prefs = config / "mimeapps.list"
        self.prefs.write_text(f"# keep\n[Default Applications]\nimage/png={DEFAULT};\nimage/gif={DEFAULT};\n")
        self.before = self.prefs.read_bytes()
        self.check_defaults()

    def invoke(self, *command, code=0):
        # Keep commands, diagnostic output and document locations out of CI failure logs.
        try:
            result = subprocess.run(command, cwd=self.home, env=self.env, capture_output=True, timeout=20)
        except (OSError, subprocess.SubprocessError):
            self.fail("Fixture process failed to start or timed out")
        self.assertEqual(result.returncode, code, "Unexpected process status")
        return result.stdout

    def check_defaults(self):
        self.assertTrue(self.before == self.prefs.read_bytes(), "Preferences changed")
        defaults = self.invoke("/usr/bin/python3", "-B", "-c", READ_DEFAULTS, "image/png", "image/gif")
        self.assertTrue(json.loads(defaults) == [DEFAULT, DEFAULT], "GIO default changed")

    def helper(self, *args, live=False, error=None):
        command = [DAEMON, "--helper", *args]
        if live:
            command = ["/usr/bin/dbus-run-session", "--dbus-daemon=/usr/bin/dbus-daemon", "--", *command]
        reply = json.loads(self.invoke(*command, code=1 if error else 0))
        self.assertTrue(reply["ok"] is (error is None), "Incorrect helper result")
        if error:
            self.assertTrue(reply["error"] == error, "Unexpected refusal")
        else:
            return reply["value"]

    def select(self, document, choice):
        apps = self.helper("open-with-list", document)["apps"]
        self.assertTrue(sorted(row["id"] for row in apps) == sorted([DEFAULT, choice]),
                        "Unexpected candidate set")
        self.assertTrue(all(row["name"] == "Viewer" for row in apps))
        self.assertFalse(self.events.exists(), "Listing launched an application")
        return next(row["token"] for row in apps if row["id"] == choice)

    def assert_events(self, expected):
        # A detached Exec child can start after the helper exits.
        if expected:
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                if self.events.exists() and len(self.events.read_bytes().splitlines()) >= len(expected):
                    break
                time.sleep(0.02)
        time.sleep(0.25)
        actual = self.events.read_text().splitlines() if self.events.exists() else []
        self.assertTrue([json.loads(line) for line in actual] == expected,
                        "Missing, duplicate or incorrect file handoff")
        self.check_defaults()

    def test_selected_exec_receives_one_path_then_default_still_opens(self):
        token = self.select(self.png, OTHER)
        reply = self.helper("open-with", self.png, OTHER, token, "--confirm")
        self.assertTrue(reply["code"] == "requested")
        chosen = ["record", OTHER, str(self.png)]
        self.assert_events([chosen])
        self.invoke("gio", "open", self.png)
        self.assert_events([chosen, ["record", DEFAULT, str(self.png)]])

    def test_private_bus_receives_one_gif_open_not_activate_or_exec(self):
        script = self.home / "service.py"
        script.write_text(SERVICE)
        services = self.apps.parent / "dbus-1/services"
        services.mkdir(parents=True)
        (services / f"{BUS}.service").write_text(
            f"[D-BUS Service]\nName={BUS}\nExec=/usr/bin/python3 -B {shlex.quote(str(script))} {BUS}\n")
        token = self.select(self.gif, ACTIVATABLE)
        reply = self.helper("open-with", self.gif, ACTIVATABLE, token, "--confirm", live=True)
        self.assertTrue(reply["code"] == "requested")
        self.assert_events([["Open", BUS, self.gif.as_uri()]])

    def test_failed_activation_never_falls_back_to_exec_or_default(self):
        token = self.select(self.gif, ACTIVATABLE)
        self.helper("open-with", self.gif, ACTIVATABLE, token, "--confirm", live=True, error="failed")
        self.assert_events([])

    def test_replaced_or_removed_recipient_never_falls_back(self):
        token = self.select(self.png, OTHER)
        app = self.apps / OTHER
        app.write_text(app.read_text().replace("Exec=record ", "Exec=record changed "))
        self.helper("open-with", self.png, OTHER, token, "--confirm", error="changed")
        app.unlink()
        self.helper("open-with", self.png, OTHER, token, "--confirm", error="changed")
        self.assert_events([])

    def test_replaced_document_invalidates_choice(self):
        token = self.select(self.png, OTHER)
        replacement = self.home / "replacement.png"
        replacement.write_bytes(self.png.read_bytes())
        replacement.replace(self.png)
        self.helper("open-with", self.png, OTHER, token, "--confirm", error="changed")
        self.assert_events([])

    def test_missing_confirmation_never_launches(self):
        token = self.select(self.png, OTHER)
        self.helper("open-with", self.png, OTHER, token, error="invalid")
        self.assert_events([])


if __name__ == "__main__":
    unittest.main()
