#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
import importlib.util
import json
import os
import re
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
                preferred = {"kwin":"kde","wayfire":"wlr","labwc":"wlr","hyprland":"hyprland","niri":"gnome","marshmallow":"wlr"}[backend]
                self.assertIn("org.freedesktop.impl.portal.ScreenCast=" + preferred + "\n", portal)
                self.assertIn("org.freedesktop.impl.portal.Screenshot=" + preferred + "\n", portal)
                self.assertEqual(data["command"][0], {"kwin":"kwin_wayland","hyprland":"Hyprland","marshmallow":"marshmallow-compositor"}.get(backend, backend))
                login = (dest / "login.sh").read_text()
                self.assertIn("MARSHMALLOW_COMPOSITOR=" + backend, login)
                self.assertIn("session_supervisor.py -- ", login)
                self.assertIn("XDG_CONFIG_HOME=" + str(dest / "config"), login)
                self.assertIn("Exec=" + str(dest / "login.sh"), (dest / ("marshmallow-" + backend + ".desktop")).read_text())
                shell_text = (dest / "shell.sh").read_text()
                self.assertEqual("export MARSHMALLOW_PROFILE_SHORTCUTS=2\n" in shell_text,
                                 backend != "kwin", "only generated profiles with bindings advertise new shortcuts")
                self.assertIn("unset MARSHMALLOW_TASK_MANAGER_SHORTCUT\n", shell_text)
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
            # Korean input (text-input-v3 through input-method-v1), focus hand-over
            # between apps and shortcut pass-through come from bundled plugins.
            plugins = re.search(r"^plugins = (.*)$", (parent / "wayfire/wayfire.ini").read_text(), re.M).group(1).split()
            for plugin in ("input-method-v1", "xdg-activation", "shortcuts-inhibit"):
                self.assertIn(plugin, plugins)
            self.assertEqual(len(plugins), len(set(plugins)))
            self.assertIn("spawn-at-startup", (parent / "niri/niri.kdl").read_text())
            ET.parse(parent / "labwc/labwc/rc.xml")
            self.assertIn("hyprland.start", (parent / "hyprland/hyprland.lua").read_text())
            legacy = parent / "hyprland-conf"
            profile.generate("hyprland", legacy, ROOT, "conf")
            self.assertIn("exec-once", (legacy / "hyprland.conf").read_text())

    def test_magnifier_reset_binding_and_marker_are_hyprland_only(self):
        with tempfile.TemporaryDirectory(prefix="mm-magnifier-") as folder:
            parent = Path(folder)
            for fmt in ("lua", "conf"):
                dest = profile.generate("hyprland", parent / fmt, ROOT, fmt)
                shell = (dest / "shell.sh").read_text()
                self.assertIn("export MARSHMALLOW_MAGNIFIER_RESET=1", shell)
                config = (dest / ("hyprland." + fmt)).read_text()
                if fmt == "lua":
                    self.assertIn('hl.bind("SUPER + ALT + 0", function() hl.config({ cursor = { zoom_factor = 1 } }) end)', config)
                else:
                    self.assertIn("bind = SUPER ALT, 0, exec, hyprctl keyword cursor:zoom_factor 1", config)
                subprocess.run(["/bin/sh", "-n", str(dest / "shell.sh")], check=True)
            for backend in ("kwin", "wayfire", "labwc", "niri"):
                dest = profile.generate(backend, parent / backend, ROOT)
                shell = (dest / "shell.sh").read_text()
                self.assertIn("unset MARSHMALLOW_MAGNIFIER_RESET", shell)
                self.assertNotIn("export MARSHMALLOW_MAGNIFIER_RESET", shell)

    def test_task_manager_shortcut_opt_in(self):
        import sys
        with tempfile.TemporaryDirectory(prefix="mm-task-profile-") as folder:
            root = Path(folder)
            variants = (("wayfire", "lua", "wayfire.ini", "<ctrl> <shift> KEY_ESC"),
                        ("labwc", "lua", "labwc/rc.xml", "C-S-Escape"),
                        ("hyprland", "lua", "hyprland.lua", "CTRL + SHIFT + Escape"),
                        ("hyprland", "conf", "hyprland.conf", "CTRL SHIFT, Escape"),
                        ("niri", "lua", "niri.kdl", "Ctrl+Shift+Escape"))
            for backend, fmt, filename, chord in variants:
                dest = root / (backend + "-" + fmt)
                profile.generate(backend, dest, ROOT, fmt, task_manager_python=Path(sys.executable))
                script = dest / "task-manager.sh"
                self.assertTrue(os.access(script, os.X_OK))
                self.assertIn("-E -s -B -m apps.native processes", script.read_text())
                subprocess.run(["/bin/sh", "-n", str(script)], check=True)
                config = (dest / filename).read_text()
                self.assertIn(chord, config)
                self.assertIn(str(script), config)
                self.assertIn("export MARSHMALLOW_TASK_MANAGER_SHORTCUT=1\n", (dest / "shell.sh").read_text())
                self.assertEqual(json.loads((dest / "profile.json").read_text())["taskManagerShortcut"],
                                 "Ctrl+Shift+Escape")
            default = profile.generate("niri", root / "default", ROOT)
            self.assertFalse((default / "task-manager.sh").exists())
            self.assertIn("unset MARSHMALLOW_TASK_MANAGER_SHORTCUT\n", (default / "shell.sh").read_text())
            self.assertNotIn("taskManagerShortcut", json.loads((default / "profile.json").read_text()))
            for backend, python in (("kwin", Path(sys.executable)), ("niri", root / "missing")):
                target = root / ("invalid-" + backend)
                with self.assertRaises(ValueError):
                    profile.generate(backend, target, ROOT, task_manager_python=python)
                self.assertFalse(target.exists())

    def test_sleep_guard_is_explicit_and_non_kwin_only(self):
        with tempfile.TemporaryDirectory(prefix="mm-guard-profile-") as folder:
            parent = Path(folder)
            for backend in ("wayfire", "labwc", "hyprland", "niri"):
                dest = profile.generate(backend, parent / backend, ROOT, sleep_guard=True)
                self.assertTrue(json.loads((dest / "profile.json").read_text())["sleepGuard"])
                login = (dest / "login.sh").read_text()
                self.assertIn("export MARSHMALLOW_SLEEP_GUARD=1", login)
                subprocess.run(["/bin/sh", "-n", str(dest / "login.sh")], check=True)
            default = profile.generate("niri", parent / "default", ROOT)
            self.assertFalse(json.loads((default / "profile.json").read_text())["sleepGuard"])
            self.assertIn("unset MARSHMALLOW_SLEEP_GUARD", (default / "login.sh").read_text())
            self.assertNotIn("export MARSHMALLOW_SLEEP_GUARD=1", (default / "login.sh").read_text())
            with self.assertRaises(ValueError):
                profile.generate("kwin", parent / "kwin", ROOT, sleep_guard=True)
            self.assertFalse((parent / "kwin").exists())

    def test_startup_apps_is_explicit_and_profile_local(self):
        with tempfile.TemporaryDirectory(prefix="mm-startup-profile-") as folder:
            parent = Path(folder)
            for backend in profile.BACKENDS:
                dest = profile.generate(backend, parent / backend, ROOT, startup_apps=True)
                login = (dest / "login.sh").read_text()
                self.assertIn("export MARSHMALLOW_STARTUP_APPS=1", login)
                self.assertTrue(json.loads((dest / "profile.json").read_text())["startupApps"])
                self.assertFalse((dest / "config/marshmallow-startup-apps.json").exists())
                subprocess.run(["/bin/sh", "-n", str(dest / "login.sh")], check=True)
            default = profile.generate("niri", parent / "default", ROOT)
            self.assertFalse(json.loads((default / "profile.json").read_text())["startupApps"])
            self.assertIn("unset MARSHMALLOW_STARTUP_APPS", (default / "login.sh").read_text())
            self.assertNotIn("export MARSHMALLOW_STARTUP_APPS=1", (default / "login.sh").read_text())

    def test_capture_shortcuts_in_supported_profiles(self):
        gesture = ROOT / "companion-shell/standalone/gesture.sh"
        capture = ["qs", "ipc", "--path", str(ROOT / "companion-shell/shell.qml"),
                   "call", "marshmallow", "capture"]
        region = " ".join([*capture, "region"])
        full = " ".join([*capture, "full"])
        def config(backend, fmt="lua"):
            files = profile.configs(backend, "/tmp/profile", "/tmp/shell.sh", str(gesture), fmt)
            return next(iter(files.values()))

        wayfire = config("wayfire")
        for action, key, command in [("region", "<super> <shift> KEY_S", region), ("full", "KEY_SYSRQ", full)]:
            self.assertIn(f"binding_mm_{action} = {key}\ncommand_mm_{action} = {command}\n", wayfire)
        labwc = ET.fromstring(config("labwc"))
        for key, command in [("W-S-s", region), ("Print", full)]:
            self.assertEqual(labwc.findtext(f".//keybind[@key='{key}']/action/command"), command)
        for key, command in [("SUPER + SHIFT + S", region), ("Print", full)]:
            self.assertIn(f'hl.bind("{key}", hl.dsp.exec_cmd("{command}"))', config("hyprland"))
        self.assertIn(f"bind = SUPER SHIFT, S, exec, {region}", config("hyprland", "conf"))
        self.assertIn(f"bind = , Print, exec, {full}", config("hyprland", "conf"))
        for key, mode in [("Super+Shift+S", "region"), ("Print", "full")]:
            argv = " ".join(json.dumps(arg) for arg in [*capture, mode])
            self.assertIn(f"{key} {{ spawn {argv}; }}", config("niri"))

    def test_switcher_shortcuts_call_shell_ipc_on_all_supported_backends(self):
        ipc = ["qs","ipc","--path",str(ROOT / "companion-shell/shell.qml"),"call","marshmallow","switcher","next"]
        command = " ".join(ipc)
        for backend, fmt, expected in (
            ("wayfire","lua","binding_mm_switcher = <super> KEY_TAB\ncommand_mm_switcher = " + command),
            ("labwc","lua",'<keybind key="W-Tab"><action name="Execute"><command>' + command),
            ("hyprland","conf","bind = SUPER, Tab, exec, " + command),
            ("hyprland","lua",'hl.bind("SUPER + Tab", hl.dsp.exec_cmd("' + command + '"))'),
            ("niri","lua","Super+Tab { spawn " + " ".join(map(json.dumps, ipc)) + "; }"),
        ):
            files = profile.configs(backend, "/tmp/profile", "/tmp/shell", str(ROOT / "companion-shell/standalone/gesture.sh"), fmt)
            self.assertIn(expected, next(iter(files.values())))

    def test_super_key_shortcuts_on_all_supported_backends(self):
        gesture = str(ROOT / "companion-shell/standalone/gesture.sh")
        ipc = ["qs", "ipc", "--path", str(ROOT / "companion-shell/shell.qml"), "call", "marshmallow"]
        line = lambda *args: " ".join([*ipc, *args])
        def config(backend, fmt="lua"):
            return next(iter(profile.configs(backend, "/tmp/profile", "/tmp/shell", gesture, fmt).values()))
        shortcuts = [("A", "toggleApps"), ("W", "toggleWindows"), ("C", "toggleControls"), ("D", "toggleDock"),
                     ("N", "toggleNotifications"), ("I", "toggleIsland"), ("L", "lockScreen"),
                     ("E", "openFileManager"), ("V", "openClipboard")]
        switches = [("SUPER", "", "next"), ("ALT", "", "next"), ("SUPER", " SHIFT", "previous"), ("ALT", " SHIFT", "previous")]

        conf = config("hyprland", "conf")
        lua = config("hyprland")
        for key, method in shortcuts:
            self.assertIn(f"bind = SUPER, {key}, exec, {line(method)}\n", conf)
            self.assertIn(f'hl.bind("SUPER + {key}", hl.dsp.exec_cmd("{line(method)}"))', lua)
        self.assertIn(f"bindr = SUPER, Super_L, exec, {line('toggleApps')}\n", conf)
        self.assertIn(f'hl.bind("SUPER + Super_L", hl.dsp.exec_cmd("{line("toggleApps")}"), {{ release = true }})', lua)
        for mod, shift, direction in switches:
            self.assertIn(f"bind = {mod}{shift}, Tab, exec, {line('switcher', direction)}\n", conf)
            self.assertIn(f'hl.bind("{mod}{shift.replace(" ", " + ")} + Tab", hl.dsp.exec_cmd("{line("switcher", direction)}"))', lua)
        # The gesture route on Super+Shift is kept.
        self.assertIn(f"bind = SUPER SHIFT, A, exec, {gesture} apps\n", conf)

        wayfire = config("wayfire")
        for key, method in shortcuts:
            self.assertRegex(wayfire, rf"binding_mm_key_\w+ = <super> KEY_{key}\ncommand_mm_key_\w+ = {line(method)}\n")
        self.assertIn(f"binding_mm_super = <super>\ncommand_mm_super = {line('toggleApps')}\n", wayfire)
        for chord, direction in [("<alt> KEY_TAB", "next"), ("<super> <shift> KEY_TAB", "previous"), ("<alt> <shift> KEY_TAB", "previous")]:
            self.assertIn(f" = {chord}\ncommand_mm_switcher", wayfire)
            self.assertIn(line("switcher", direction), wayfire)
        names = re.findall(r"^(binding_mm_\w+) =", wayfire, re.M)
        self.assertEqual(len(names), len(set(names)), "every Wayfire binding has its own name")

        labwc = ET.fromstring(config("labwc"))
        for key, method in shortcuts:
            self.assertEqual(labwc.findtext(f".//keybind[@key='W-{key.lower()}']/action/command"), line(method))
        for key, direction in [("W-Tab", "next"), ("A-Tab", "next"), ("W-S-Tab", "previous"), ("A-S-Tab", "previous")]:
            self.assertEqual(labwc.findtext(f".//keybind[@key='{key}']/action/command"), line("switcher", direction))
        tap = labwc.find(".//keybind[@key='Super_L']")
        self.assertEqual(tap.get("onRelease"), "yes")
        self.assertEqual(tap.findtext("action/command"), line("toggleApps"))
        keys = [bind.get("key") for bind in labwc.iter("keybind")]
        self.assertEqual(len(keys), len(set(keys)))

        niri = config("niri")
        for key, method in shortcuts:
            self.assertIn(f"Super+{key} {{ spawn " + " ".join(map(json.dumps, [*ipc, method])) + "; }", niri)
        for chord, direction in [("Alt+Tab", "next"), ("Super+Shift+Tab", "previous"), ("Alt+Shift+Tab", "previous")]:
            self.assertIn(f"    {chord} {{ spawn " + " ".join(map(json.dumps, [*ipc, "switcher", direction])) + "; }", niri)


    def test_custom_shortcuts_render_all_supported_profiles_and_metadata(self):
        overrides = ["apps=super+ctrl+k", "controls=Super+Ctrl+J"]
        with tempfile.TemporaryDirectory(prefix="mm-shortcuts-") as folder:
            for backend, fmt, name, chord in (
                ("wayfire", "lua", "wayfire.ini", "<super> <ctrl> KEY_K"),
                ("labwc", "lua", "labwc/rc.xml", 'key="W-C-k"'),
                ("hyprland", "conf", "hyprland.conf", "bind = SUPER CTRL, K, exec,"),
                ("hyprland", "lua", "hyprland.lua", 'hl.bind("SUPER + CTRL + K"'),
                ("niri", "lua", "niri.kdl", "Super+Ctrl+K { spawn"),
            ):
                dest = Path(folder) / (backend + "-" + fmt)
                profile.generate(backend, dest, ROOT, fmt, shortcuts=overrides)
                data = json.loads((dest / "profile.json").read_text())
                self.assertEqual(data["shortcuts"]["apps"], "Super+Ctrl+K")
                self.assertEqual(data["shortcuts"]["controls"], "Super+Ctrl+J")
                self.assertEqual(data["shortcuts"]["lock"], "Super+L")
                config = (dest / name).read_text()
                self.assertIn(chord, config)
                self.assertIn("toggleApps", config)
                shell = (dest / "shell.sh").read_text()
                self.assertIn("MARSHMALLOW_PROFILE_KEYMAP=", shell)
                self.assertIn('"apps":"Super+Ctrl+K"', shell)
                subprocess.run(["/bin/sh", "-n", str(dest / "shell.sh")], check=True)

    def test_shortcut_validation_is_atomic_and_preserves_reserved_bindings(self):
        with tempfile.TemporaryDirectory(prefix="mm-invalid-shortcuts-") as folder:
            dest = Path(folder) / "new"
            for overrides in (["apps=Super+C"], ["apps=Super+Ctrl+K", "dock=Super+Ctrl+K"],
                              ["apps=Super+Shift+S"], ["apps=Alt+Tab"], ["apps=Super+Ctrl+K;exec"],
                              ["unknown=Super+Ctrl+K"], ["apps=Super+Ctrl+K", "apps=Super+Ctrl+J"]):
                with self.assertRaises(ValueError):
                    profile.generate("niri", dest, ROOT, shortcuts=overrides)
                self.assertFalse(dest.exists())
            with self.assertRaises(ValueError):
                profile.generate("kwin", dest, ROOT, shortcuts=["apps=Super+Ctrl+K"])
            self.assertFalse(dest.exists())
            self.assertEqual(profile.shortcut_map(["apps=Super+C", "controls=Super+A"])["apps"], "Super+C")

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
