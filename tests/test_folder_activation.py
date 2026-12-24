#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise the built standalone daemon's open-folder helper, never a user's desktop."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
DAEMON = Path(os.environ.get("MARSHMALLOW_DAEMON")
              or ROOT / "companion-shell/standalone/rust/target/debug/marshmallow-daemon").resolve()
BUS_NAME = "org.example.MallowFolders"
DESKTOP_ID = f"vendor-{BUS_NAME}.desktop"

# Share one append-only log across the service, fallback manager and Exec.
# A second request, an accidental Activate or a second URI must all be visible.
SERVICE = """import json, sys
from pathlib import Path
from gi.repository import Gio

app = Gio.Application(application_id=sys.argv[1], flags=Gio.ApplicationFlags.HANDLES_OPEN)
def record(method, *uris):
    with (Path.home() / "events").open("a") as log:
        print(json.dumps([method, app.get_application_id(), *uris]), file=log)
app.connect("activate", lambda app: record("Activate"))
app.connect("open", lambda app, files, count, hint: record("Open", *(f.get_uri() for f in files)))
sys.exit(app.run([sys.argv[0], "--gapplication-service"]))
"""

RECORDER = """#!/usr/bin/python3
import json, os, sys
from pathlib import Path
with (Path.home() / "events").open("a") as log:
    print(json.dumps([Path(sys.argv[0]).name, *sys.argv[1:]]), file=log)
sys.exit(int(os.environ.get("RECORDER_EXIT", "0")))
"""


class FolderActivationTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(DAEMON.is_file(), f"Build marshmallow-daemon or set MARSHMALLOW_DAEMON: {DAEMON}")
        temp = tempfile.TemporaryDirectory(prefix="mallow-folder-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.home = self.root / "내 폴더 #100%"
        self.tools = self.root / "bin"
        self.data = self.root / "data"
        runtime = self.root / "runtime"
        config = self.root / "config"
        for path in (self.home, self.tools, runtime, config):
            path.mkdir(mode=0o700)
        (config / "mimeapps.list").write_text(f"[Default Applications]\ninode/directory={DESKTOP_ID};\n")
        # Only real GIO or our own recorders may be found on PATH.
        (self.tools / "gio").symlink_to("/usr/bin/gio")
        self.recorder = self.tools / "fixture-files"
        self.recorder.write_text(RECORDER)
        self.recorder.chmod(0o700)
        (self.tools / "nautilus").symlink_to(self.recorder)
        self.env = {"HOME": str(self.home), "LANG": "C.UTF-8", "PATH": str(self.tools),
                    "XDG_CONFIG_HOME": str(config), "XDG_CONFIG_DIRS": str(self.root / "etc"),
                    "XDG_DATA_HOME": str(self.data), "XDG_DATA_DIRS": str(self.root / "share"),
                    "XDG_RUNTIME_DIR": str(runtime), "XDG_CURRENT_DESKTOP": "marshmallow",
                    "GIO_USE_VFS": "local"}

    def install(self, *, dbus, executable):
        desktop = self.data / "applications/vendor" / f"{BUS_NAME}.desktop"
        desktop.parent.mkdir(parents=True)
        desktop.write_text("[Desktop Entry]\nType=Application\nName=Folder fixture\nMimeType=inode/directory;\n"
                           + ("DBusActivatable=true\n" if dbus else "")
                           + ("Exec=fixture-files --default %F\n" if executable else ""))

    def open_home(self, *, live=False, error=None):
        command = [str(DAEMON), "--helper", "open-folder", "~"]
        if live:
            command = ["/usr/bin/dbus-run-session", "--dbus-daemon=/usr/bin/dbus-daemon", "--", *command]
        else:
            self.env["DBUS_SESSION_BUS_ADDRESS"] = "disabled:"
        result = subprocess.run(command, cwd=self.root, env=self.env, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 1 if error else 0, result.stdout + result.stderr)
        reply = json.loads(result.stdout)
        if error:
            self.assertFalse(reply["ok"])
            self.assertEqual(reply["error"], error)
            return
        self.assertTrue(reply["ok"], reply)
        value = reply["value"]
        self.assertIs(value["requested"], True)
        self.assertEqual(value["path"], str(self.home))
        self.assertEqual(value["default"]["configured"], DESKTOP_ID)
        if value["route"] == "default":
            self.assertEqual(value["app"]["id"], DESKTOP_ID)
            self.assertIsNone(value["default"]["skipped"])
        return value

    def expect_once(self, *event):
        # gio launch can return before its Exec child starts.
        log = self.home / "events"
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if log.exists() and log.read_text().endswith("\n"):
                break
            time.sleep(0.02)
        self.assertTrue(log.exists(), f"No delivery for {event}")
        # Catch an extra detached fallback starting just after the first reply.
        time.sleep(0.25)
        self.assertEqual([json.loads(line) for line in log.read_text().splitlines()], [list(event)])

    def check_service(self, *, executable):
        self.install(dbus=True, executable=executable)
        (self.tools / "gapplication").symlink_to("/usr/bin/gapplication")
        script = self.root / "service.py"
        script.write_text(SERVICE)
        services = self.data / "dbus-1/services"
        services.mkdir(parents=True)
        (services / f"{BUS_NAME}.service").write_text(
            f"[D-BUS Service]\nName={BUS_NAME}\nExec=/usr/bin/python3 -B {shlex.quote(str(script))} {BUS_NAME}\n")
        self.assertEqual(self.open_home(live=True)["route"], "default")
        self.expect_once("Open", BUS_NAME, self.home.as_uri())

    def test_private_bus_opens_home_instead_of_running_exec(self):
        self.check_service(executable=True)

    def test_private_bus_opens_home_without_exec(self):
        self.check_service(executable=False)

    def test_dbus_only_selects_installed_basename_not_flattened_id(self):
        self.install(dbus=True, executable=False)
        (self.tools / "gapplication").symlink_to(self.recorder)
        self.assertEqual(self.open_home()["route"], "default")
        self.expect_once("gapplication", "launch", BUS_NAME, str(self.home))

    def test_rejected_activation_never_runs_exec_or_another_manager(self):
        self.install(dbus=True, executable=True)
        (self.tools / "gapplication").symlink_to(self.recorder)
        self.env["RECORDER_EXIT"] = "1"
        self.open_home(error="file-manager-open-failed")
        self.expect_once("gapplication", "launch", BUS_NAME, str(self.home))

    def test_missing_activation_tool_uses_one_manager_instead_of_exec(self):
        self.install(dbus=True, executable=True)
        value = self.open_home()
        self.assertEqual(value["route"], "file-manager")
        self.assertEqual(value["default"]["skipped"], "launcher-unavailable")
        self.expect_once("nautilus", str(self.home))

    def test_exec_only_default_receives_one_path_via_gio(self):
        self.install(dbus=False, executable=True)
        self.assertEqual(self.open_home()["route"], "default")
        self.expect_once("fixture-files", "--default", str(self.home))

    def test_uninstalled_default_uses_one_fallback_manager(self):
        value = self.open_home()
        self.assertEqual(value["route"], "file-manager")
        self.assertEqual(value["default"]["skipped"], "default-unavailable")
        self.expect_once("nautilus", str(self.home))


if __name__ == "__main__":
    unittest.main()
