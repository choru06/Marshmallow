#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run generated login scripts against private buses and a fake supervisor."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("session_profile", ROOT / "companion-shell/standalone/session_profile.py")
profile = importlib.util.module_from_spec(spec)
spec.loader.exec_module(profile)

BUS_ID = ["busctl", "--user", "--json=short", "call", "org.freedesktop.DBus",
          "/org/freedesktop/DBus", "org.freedesktop.DBus", "GetId"]


class LoginTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="mm-login-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repo = self.root / "repo"
        standalone = self.repo / "companion-shell/standalone"
        standalone.mkdir(parents=True)
        for name in ("start.sh", "gesture.sh"):
            (standalone / name).touch()
        (standalone / "session_supervisor.py").write_text(
            "import json, os, subprocess, sys\n"
            "bus = json.loads(subprocess.check_output(" + repr(BUS_ID) + ", text=True))\n"
            "print(json.dumps({'bus': bus, 'args': sys.argv[1:], 'daemon': os.environ['MARSHMALLOW_DAEMON'], "
            "'config': os.environ['XDG_CONFIG_HOME'], 'stale': [k for k in ('KDE_FULL_SESSION', "
            "'KDE_SESSION_VERSION', 'KDE_SESSION_UID', 'NIRI_SOCKET', 'MARSHMALLOW_SESSION_CONTROL', "
            "'MARSHMALLOW_HYPRLAND_FORMAT') if k in os.environ]}))\n", encoding="utf-8")
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for name in ("busctl", "dbus-run-session", "dbus-daemon"):
            executable = shutil.which(name)
            self.assertIsNotNone(executable, name)
            (self.bin / name).symlink_to(executable)
        (self.bin / "python3").symlink_to(sys.executable)
        # Never launch a real compositor or require root/TTY access in a test.
        self.executable(self.bin / "id", "printf '1000\\n'\n")
        for name in ("qs", "niri", "kwin_wayland", "wayfire", "labwc", "Hyprland", "marshmallow-compositor"):
            self.executable(self.bin / name, "exit 99\n")
        self.bundle = self.executable(self.repo / "companion-shell/bin/marshmallow-daemon")
        self.build = self.repo / "build/standalone-rust/release/marshmallow-daemon"
        self.env = {"PATH": str(self.bin), "HOME": str(self.root), "KDE_FULL_SESSION": "true",
                    "KDE_SESSION_VERSION": "6", "KDE_SESSION_UID": "1000", "NIRI_SOCKET": "/old/socket",
                    "MARSHMALLOW_SESSION_CONTROL": "/old/control", "MARSHMALLOW_HYPRLAND_FORMAT": "conf"}

    def executable(self, path, script="exit 0\n"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\n" + script, encoding="utf-8")
        path.chmod(0o700)
        return path

    def generate(self, name, backend="niri", **options):
        return profile.generate(backend, self.root / name, self.repo, **options)

    def run_login(self, dest, **env):
        # Keep a real outer bus alive; the fake supervisor reports its own bus
        # identity. Query the outer bus again after login exits.
        wrapper = ("import json, subprocess, sys\n"
                   "cmd = " + repr(BUS_ID) + "\n"
                   "before = json.loads(subprocess.check_output(cmd, text=True))\n"
                   "result = subprocess.run(['/bin/sh', sys.argv[1]], capture_output=True, text=True)\n"
                   "after = json.loads(subprocess.check_output(cmd, text=True))\n"
                   "print(json.dumps({'before': before, 'after': after, 'code': result.returncode, "
                   "'out': result.stdout, 'err': result.stderr}))\n")
        result = subprocess.run([str(self.bin / "dbus-run-session"), "--", sys.executable, "-B", "-c", wrapper,
                                 str(dest / "login.sh")], env={**self.env, **env},
                                capture_output=True, text=True, timeout=10, check=True)
        value = json.loads(result.stdout)
        self.assertEqual(value["before"], value["after"])
        return value

    def test_private_bus_replaces_inherited_bus_and_avoids_niri_session_import(self):
        for backend in profile.BACKENDS:
            with self.subTest(backend=backend):
                dest = self.generate(backend, backend, session_bus="private")
                data = json.loads((dest / "profile.json").read_text())
                self.assertEqual(data["sessionBus"], "private")
                if backend == "niri":
                    self.assertNotIn("--session", data["command"])
                result = self.run_login(dest)
                self.assertEqual(result["code"], 0, result["err"])
                child = json.loads(result["out"])
                self.assertNotEqual(child["bus"], result["before"])
                self.assertEqual(child["args"], ["--", *data["command"]])
                self.assertEqual(child["config"], str(dest / "config"))
                self.assertEqual(child["stale"], ["MARSHMALLOW_HYPRLAND_FORMAT"] if backend == "hyprland" else [])

    def test_default_inherits_bus_and_preserves_legacy_niri_command(self):
        dest = self.generate("default")
        data = json.loads((dest / "profile.json").read_text())
        self.assertEqual(data["sessionBus"], "inherit")
        self.assertIn("--session", data["command"])
        result = self.run_login(dest)
        self.assertEqual(result["code"], 0, result["err"])
        self.assertEqual(json.loads(result["out"])["bus"], result["before"])

    def test_default_without_inherited_bus_starts_session_bus(self):
        dest = self.generate("no-inherited-bus")
        result = subprocess.run(["/bin/sh", str(dest / "login.sh")], env=self.env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["bus"])

    def test_login_resolves_installed_build_path_and_explicit_daemons(self):
        dest = self.generate("resolution")
        build = self.executable(self.build)
        path = self.executable(self.bin / "marshmallow-daemon")
        override = self.executable(self.root / "override")
        for expected, env in ((override, {"MARSHMALLOW_DAEMON": str(override)}),
                              (self.bundle, {}), (build, {}), (path, {})):
            result = self.run_login(dest, **env)
            self.assertEqual(result["code"], 0, result["err"])
            self.assertEqual(json.loads(result["out"])["daemon"], str(expected))
            if expected in (self.bundle, build):
                expected.unlink()
        result = self.run_login(dest, MARSHMALLOW_DAEMON=str(self.root / "missing"))
        self.assertNotEqual(result["code"], 0)
        self.assertEqual(result["out"], "")
        self.assertIn("Rust daemon", result["err"])

    def test_private_bus_missing_runner_fails_before_supervisor(self):
        dest = self.generate("no-runner", session_bus="private")
        (self.bin / "dbus-run-session").unlink()
        result = subprocess.run(["/bin/sh", str(dest / "login.sh")],
                                env={**self.env, "DBUS_SESSION_BUS_ADDRESS": "unix:path=/old/bus"},
                                capture_output=True, text=True, timeout=5)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("dbus-run-session", result.stderr)

    def test_invalid_bus_policy_does_not_create_profile(self):
        with self.assertRaises(ValueError):
            self.generate("invalid", session_bus="unknown")
        self.assertFalse((self.root / "invalid").exists())


if __name__ == "__main__":
    unittest.main()
