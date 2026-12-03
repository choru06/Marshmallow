#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("session_profile", ROOT / "companion-shell/standalone/session_profile.py")
profile = importlib.util.module_from_spec(spec)
spec.loader.exec_module(profile)


class SessionProfileTests(unittest.TestCase):
    def test_all_candidates_generate_isolated_profiles(self):
        with tempfile.TemporaryDirectory(prefix="mm-profile-") as folder:
            parent = Path(folder)
            for backend in profile.BACKENDS:
                dest = parent / backend
                profile.generate(backend, dest, ROOT)
                data = json.loads((dest / "profile.json").read_text())
                self.assertEqual(data["backend"], backend)
                self.assertEqual(data["configuration"], str(dest / "config"))
                portal = (dest / "config/xdg-desktop-portal/portals.conf").read_text()
                preferred = {"kwin":"kde","wayfire":"wlr","labwc":"wlr","hyprland":"hyprland","niri":"gnome"}[backend]
                self.assertIn("org.freedesktop.impl.portal.ScreenCast=" + preferred + "\n", portal)
                self.assertIn("org.freedesktop.impl.portal.Screenshot=" + preferred + "\n", portal)
                self.assertEqual(data["command"][0], {"kwin":"kwin_wayland","hyprland":"Hyprland"}.get(backend, backend))
                login = (dest / "login.sh").read_text()
                self.assertIn("MARSHMALLOW_COMPOSITOR=" + backend, login)
                self.assertIn("session_supervisor.py -- ", login)
                self.assertIn("XDG_CONFIG_HOME=" + str(dest / "config"), login)
                self.assertIn("Exec=" + str(dest / "login.sh"), (dest / ("marshmallow-" + backend + ".desktop")).read_text())
                for name in ("login.sh", "shell.sh"):
                    subprocess.run(["/bin/sh", "-n", str(dest / name)], check=True)
                    self.assertTrue(os.access(dest / name, os.X_OK))
                # Never launch a compositor from a desktop, even if fake tools are present.
                result = subprocess.run(["/bin/sh", str(dest / "login.sh")], env={**os.environ, "WAYLAND_DISPLAY": "wayland-0"}, capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("fresh TTY", result.stderr)
                with self.assertRaises(FileExistsError):
                    profile.generate(backend, dest, ROOT)
            self.assertIn("autostart_wf_shell = false", (parent / "wayfire/wayfire.ini").read_text())
            self.assertIn("spawn-at-startup", (parent / "niri/niri.kdl").read_text())
            ET.parse(parent / "labwc/labwc/rc.xml")
            self.assertIn("hyprland.start", (parent / "hyprland/hyprland.lua").read_text())
            legacy = parent / "hyprland-conf"
            profile.generate("hyprland", legacy, ROOT, "conf")
            self.assertIn("exec-once", (legacy / "hyprland.conf").read_text())

    def test_refuses_paths_that_can_change_config_grammar(self):
        with tempfile.TemporaryDirectory(prefix="mm-profile-") as folder:
            parent = Path(folder)
            for name in ("bad path", "bad;path", "bad%path", "bad\npath"):
                with self.assertRaises(ValueError):
                    profile.generate("kwin", parent / name, ROOT)
                self.assertFalse((parent / name).exists())
            existing = parent / "existing"
            existing.mkdir()
            sentinel = existing / "do-not-edit"
            sentinel.write_text("original")
            with self.assertRaises(FileExistsError):
                profile.generate("kwin", existing, ROOT)
            self.assertEqual(sentinel.read_text(), "original")
            link = parent / "link"
            link.symlink_to(existing, target_is_directory=True)
            with self.assertRaises(ValueError):
                profile.generate("kwin", link / "new", ROOT)
            self.assertFalse((existing / "new").exists())


if __name__ == "__main__":
    unittest.main()
