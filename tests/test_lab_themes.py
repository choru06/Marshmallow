#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Per-app theme plans: real files, fake executables, no application launches."""
from copy import deepcopy
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("lab_theme_adapter", ROOT / "apps/lab/theme_adapter.py")
adapter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)
PALETTE = json.loads((ROOT / "source/palettes.json").read_text())["Strawberry"]
try:
    HAS_QT_WIDGETS = importlib.util.find_spec("PySide6.QtWidgets") is not None
except ModuleNotFoundError:
    HAS_QT_WIDGETS = False


def exec_literal(value):
    """Serialize one literal argument with both Desktop Entry escaping layers."""
    quoted = '"' + "".join("\\" + c if c in ('"', "\\", "$", "`") else "%%" if c == "%" else c for c in value) + '"'
    return quoted.replace("\\", "\\\\")


class LabThemeTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory(prefix="mm-lab-themes-")
        self.addCleanup(self.work.cleanup)
        self.root = Path(self.work.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.exe = self.bin / "sample-app"
        # This file is never executed. It is only resolved and checked for +x.
        self.exe.write_text("#!/usr/bin/env python3\nraise RuntimeError('must not be launched by planning')\n")
        self.exe.chmod(0o755)
        self.cwd = self.root / "작업 폴더"
        self.cwd.mkdir()
        self.desktop = self.root / "sample.desktop"
        self.desktop.write_text("[Desktop Entry]\nType=Application\nExec=sample-app %F\n")
        self.entry = {"id": "org.example.Sample", "name": "예제 앱", "desktopFile": str(self.desktop),
                      "Exec": "sample-app %F", "Path": str(self.cwd), "Icon": "example-icon",
                      "Type": "Application", "Terminal": False, "DBusActivatable": False}
        self.environment = {"PATH": str(self.bin), "XDG_DATA_DIRS": "/existing/share:/usr/share",
                            "KEEP_THIS": "unchanged", "GTK_THEME": "Original"}

    def plan(self, profile=None, **kwargs):
        return adapter.build_launch_plan(self.entry, profile or {}, self.root / "private cache",
                                         dark=kwargs.pop("dark", False), palette=PALETTE,
                                         environment=self.environment, **kwargs)

    def test_profile_normalization_and_invalid_payloads(self):
        self.assertEqual(adapter.validate_profile({}), adapter.DEFAULT_PROFILE)
        self.assertEqual(adapter.validate_profile({"accent": "#abcdef"})["accent"], "#ABCDEF")
        for radius in (8, 28, 29, 40):
            self.assertEqual(adapter.validate_profile({"radius": radius})["radius"], radius)
        for value in (["qt"], {"engine": "electron"}, {"appearance": "automatic"}, {"flavour": "Unknown"},
                      {"radius": True}, {"radius": 7}, {"radius": 41}, {"radius": 16.0},
                      {"accent": "#abc"}, {"accent": "red; background: url(anything)"},
                      {"Exec": "sample-app"}, {"environment": {}}, {"css": "QWidget{}"}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                adapter.validate_profile(value)

    def test_quoted_native_arguments_remain_literal_and_in_order(self):
        arguments = ["a b", "세미;콜론", "$HOME", "$(touch never)", "`uname`", 'quote"here',
                     "slash\\tail", "100% ready", "", "--", "-document-name"]
        self.entry["Exec"] = " ".join(exec_literal(value) for value in [str(self.exe), *arguments])
        support = adapter.profile_support(self.entry, "qt")
        self.assertTrue(support["supported"], support)
        self.assertEqual(support["argv"], [str(self.exe), *arguments])
        plan = self.plan()
        self.assertEqual(plan["argv"][0], str(self.exe))
        self.assertEqual(plan["argv"][1:3], ["-stylesheet", plan["styleFile"]])
        self.assertEqual(plan["argv"][3:], arguments)
        self.assertEqual(plan["cwd"], str(self.cwd))
        self.assertEqual(plan["env"], {})

    def test_field_codes_expand_once_without_retokenizing_metadata(self):
        self.entry.update(name='앱 %F ; "quoted" $NAME', Icon="icon %U with spaces")
        self.entry["Exec"] = "sample-app %i --caption=%c %k %% %U %d"
        support = adapter.profile_support(self.entry, "qt")
        self.assertTrue(support["supported"], support)
        self.assertEqual(support["argv"], ["sample-app", "--icon", "icon %U with spaces",
                         '--caption=앱 %F ; "quoted" $NAME', str(self.desktop), "%"])
        self.entry["Icon"] = ""
        self.assertNotIn("--icon", adapter.profile_support(self.entry, "qt")["argv"])
        for code in "fFuU":
            self.entry["Exec"] = "sample-app --native %" + code
            self.assertEqual(adapter.profile_support(self.entry, "qt")["argv"], ["sample-app", "--native"])

    def test_ambiguous_exec_syntax_is_blocked(self):
        invalid = ["sample-app '%c'", 'sample-app "%c"', "sample-app --file=%f",
                   "sample-app --icon=%i", "sample-app %F %u", "sample-app %Z", "sample-app %",
                   'sample-app "unfinished', 'sample-app before"quoted"', 'sample-app "quoted"after',
                   "sample-app $HOME", "sample-app a;touch", "sample-app $(touch)",
                   'sample-app "literal$HOME"', "./sample-app", "%c --option", "NAME=sample-app"]
        for command in invalid:
            with self.subTest(command=command):
                support = adapter.profile_support({**self.entry, "Exec": command}, "qt")
                self.assertFalse(support["supported"], support)
                self.assertTrue(support["reason"])
                self.assertEqual(support["argv"], [])

    def test_raw_keys_and_decoded_catalogue_values_are_not_decoded_twice(self):
        self.entry.pop("Icon")
        self.entry["icon"] = "fallback-icon"
        self.entry["Exec"] = "sample-app %i %c %k"
        self.entry["name"] = "한글\\name %i"
        self.entry["Path"] = str(self.cwd / "literal\\name")
        support = adapter.profile_support(self.entry, "gtk3")
        self.assertTrue(support["supported"], support)
        self.assertEqual(support["cwd"], self.entry["Path"])
        self.assertIn("한글\\name %i", support["argv"])
        self.entry["keys"] = {"Path": str(self.cwd).replace(" ", "\\s"), "Icon": "raw\\sicon"}
        support = adapter.profile_support(self.entry, "gtk3")
        self.assertEqual(support["cwd"], str(self.cwd))
        self.assertEqual(support["argv"][1:3], ["--icon", "raw icon"])
        self.entry["keys"]["DBusActivatable"] = "true"
        self.entry.pop("DBusActivatable")
        self.assertEqual(adapter.profile_support(self.entry, "gtk3")["code"], "dbus-activation")

    def test_special_launch_routes_are_not_wrapped(self):
        flags = {"Terminal": True, "DBusActivatable": "true", "X-Flatpak": "org.example.App",
                 "X-SnapInstanceName": "sample", "X-KDE-SubstituteUID": True,
                 "PrefersNonDefaultGPU": True, "X-DBUS-StartupType": "Unique", "Hidden": True}
        for key, value in flags.items():
            with self.subTest(key=key):
                self.assertFalse(adapter.profile_support({**self.entry, key: value}, "qt")["supported"])
        for command in ("sh", "bash", "env", "pkexec", "flatpak", "snap", "electron", "node", "wine", "java"):
            for engine in adapter.ENGINES:
                with self.subTest(command=command, engine=engine):
                    self.assertFalse(adapter.profile_support({**self.entry, "Exec": command + " --literal"}, engine)["supported"])
        self.assertFalse(adapter.profile_support({**self.entry, "Terminal": "yes"}, "qt")["supported"])
        self.assertFalse(adapter.profile_support({**self.entry, "Terminal": 1}, "qt")["supported"])

    def test_qt_conflicting_options_and_interpreter_injection_are_blocked(self):
        for suffix in ("-stylesheet own.qss", "-stylesheet=own.qss", "--stylesheet own.qss"):
            self.assertEqual(adapter.profile_support({**self.entry, "Exec": "sample-app " + suffix}, "qt")["code"], "existing-stylesheet")
        self.assertEqual(adapter.profile_support({**self.entry, "Exec": "python3 script.py"}, "qt")["code"], "interpreter-arguments")
        self.assertTrue(adapter.profile_support({**self.entry, "Exec": "python3 script.py"}, "gtk3")["supported"])
        self.entry["Exec"] = "sample-app -style Fusion --new-window %U"
        self.assertEqual(self.plan()["argv"][3:], ["-style", "Fusion", "--new-window"])

    def test_recommendations_do_not_infer_gtk_version_from_categories(self):
        self.assertEqual(adapter.recommend_engine({"id": "org.kde.dolphin.desktop"}), "qt")
        self.assertEqual(adapter.recommend_engine({"id": "org.gnome.Meld"}), "gtk3")
        self.assertIsNone(adapter.recommend_engine({"id": "org.example.App", "Categories": "GTK;GNOME;"}))
        self.assertFalse(adapter.profile_support({**self.entry, "id": "org.gnome.Meld"}, "qt")["supported"])
        self.assertTrue(adapter.profile_support({**self.entry, "id": "org.gnome.Meld"}, "gtk3")["supported"])
        for app_id in ("org.gnome.TextEditor", "org.kde.neochat", "code.desktop"):
            for engine in adapter.ENGINES:
                with self.subTest(app_id=app_id, engine=engine):
                    self.assertEqual(adapter.profile_support({**self.entry, "id": app_id}, engine)["code"], "unsupported-toolkit")

    def test_qt_profile_generates_palette_radius_and_accent_foreground(self):
        original = deepcopy((self.entry, self.environment, PALETTE))
        before_desktop = self.desktop.read_bytes()
        before_exe = self.exe.read_bytes()
        plan = self.plan({"accent": "#ffff00", "radius": 28})
        css = Path(plan["styleFile"]).read_text()
        self.assertIn("border-radius: 28px", css)
        self.assertIn("background: #FFFF00; color: #000000", css)
        self.assertNotIn("url(", css)
        self.assertEqual(plan["palette"]["on_accent"], "#000000")
        self.assertEqual((self.entry, self.environment, PALETTE), original)
        self.assertEqual(self.desktop.read_bytes(), before_desktop)
        self.assertEqual(self.exe.read_bytes(), before_exe)
        darker = self.plan({"accent": "#111111", "radius": 8})
        self.assertEqual(darker["palette"]["on_accent"], "#FFFFFF")
        self.assertNotEqual(darker["styleFile"], plan["styleFile"])
        self.assertEqual(plan["generatedFiles"], [plan["styleFile"]])
        self.assertEqual(self.plan({"accent": "#ffff00", "radius": 28})["styleFile"], plan["styleFile"])

    def test_gtk_profile_only_changes_child_theme_and_keeps_native_argv(self):
        self.entry["Exec"] = "sample-app --native %F"
        plan = self.plan({"engine": "gtk3", "accent": "#111111", "radius": 8}, dark=True)
        self.assertEqual(plan["argv"], [str(self.exe), "--native"])
        self.assertEqual(set(plan["env"]), {"GTK_THEME", "XDG_DATA_DIRS"})
        self.assertTrue(plan["env"]["GTK_THEME"].endswith(":dark"))
        self.assertTrue(plan["env"]["XDG_DATA_DIRS"].endswith(":" + self.environment["XDG_DATA_DIRS"]))
        self.assertEqual(self.environment["GTK_THEME"], "Original")
        self.assertEqual(len(plan["generatedFiles"]), 2)
        css = Path(plan["styleFile"]).read_text()
        self.assertIn("border-radius: 8px", css)
        self.assertIn("/Adwaita/gtk-dark.css", css)
        self.assertIn("color: #FFFFFF", css)
        self.assertEqual(Path(plan["generatedFiles"][0]).read_bytes(), Path(plan["generatedFiles"][1]).read_bytes())
        self.environment.pop("XDG_DATA_DIRS")
        light = self.plan({"engine": "gtk3", "appearance": "light"})
        self.assertFalse(light["env"]["GTK_THEME"].endswith(":dark"))
        self.assertTrue(light["env"]["XDG_DATA_DIRS"].endswith(":/usr/local/share:/usr/share"))
        self.assertIn("/Adwaita/gtk.css", Path(light["styleFile"]).read_text())

    def test_custom_accent_keeps_readable_focus_without_replacing_selected_fill(self):
        for filename, accent in (("palettes.json", "#FFFFFF"), ("dark-palettes.json", "#000000")):
            palettes = json.loads((ROOT / "source" / filename).read_text())
            for flavour, palette in palettes.items():
                with self.subTest(filename=filename, flavour=flavour):
                    colours = adapter._colours(palette, accent)
                    self.assertEqual(colours["accent"], accent)
                    self.assertEqual(colours["focus"], palette["ink"])
                    self.assertEqual(colours["on_accent"], "#000000" if accent == "#FFFFFF" else "#FFFFFF")
                    self.assertEqual(adapter._colours(palette, "")["focus"], palette["accent"])
        gtk = self.plan({"engine": "gtk3", "accent": "#ffffff", "radius": 40})
        css = Path(gtk["styleFile"]).read_text()
        self.assertIn("@define-color mm_accent #FFFFFF;", css)
        self.assertIn("border-radius: 40px;", css)
        self.assertIn("expander:focus > title { outline-color: #493239; }", css)
        self.assertIn("box-shadow: inset 0 0 0 2px #493239,", css)
        self.assertIn("button.suggested-action:focus { outline-color: #000000; }", css)

    @unittest.skipUnless(HAS_QT_WIDGETS, "Optional native control verification needs PySide6.QtWidgets.")
    def test_qt_native_controls_render_round_focus_and_working_spin_arrows(self):
        # A separate QApplication also verifies the actual -stylesheet option,
        # including its space-containing path. It does not launch the desktop
        # entry, and cannot conflict with QtSvg tests' QGuiApplication instance.
        probe = textwrap.dedent("""
            import json, sys
            from PySide6.QtCore import QPoint, Qt, qInstallMessageHandler
            from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget,
                QPushButton, QLineEdit, QSpinBox, QStyle, QStyleOptionSpinBox)
            from PySide6.QtTest import QTest

            warnings = []
            qInstallMessageHandler(lambda kind, context, message: warnings.append(message))
            app = QApplication(['Marshmallow Theme Test', '-stylesheet', sys.argv[1]])
            app.setStyle('Fusion')
            window = QMainWindow()
            central = QWidget()
            window.setCentralWidget(central)
            window.resize(300,230)
            button = QPushButton('Button', central)
            button.setGeometry(20,20,240,48)
            line = QLineEdit('Input', central)
            line.setGeometry(20,80,240,48)
            spin = QSpinBox(central)
            spin.setValue(10)
            spin.setGeometry(20,140,240,48)
            window.show()
            app.processEvents()
            line.setFocus(Qt.TabFocusReason)
            app.processEvents()
            image = window.grab().toImage()
            button_origin = button.mapTo(window, QPoint(0,0))
            line_origin = line.mapTo(window, QPoint(0,0))
            result = {
                'arguments': app.arguments(),
                'buttonCorner': image.pixelColor(button_origin + QPoint(1,1)).name(),
                'buttonFill': image.pixelColor(button_origin + QPoint(6,24)).name(),
                'focusPixel': image.pixelColor(line_origin + QPoint(120,1)).name(),
            }
            option = QStyleOptionSpinBox()
            spin.initStyleOption(option)
            spin_image = spin.grab().toImage()
            background = spin_image.pixelColor(30,10)
            pixels, values = [], []
            for control in (QStyle.SC_SpinBoxUp, QStyle.SC_SpinBoxDown):
                rect = spin.style().subControlRect(QStyle.CC_SpinBox, option, control, spin)
                interior = rect.adjusted(3,3,-3,-3)
                pixels.append(sum(
                    max(abs(colour.red()-background.red()), abs(colour.green()-background.green()),
                        abs(colour.blue()-background.blue())) > 40
                    for y in range(interior.top(), interior.bottom()+1)
                    for x in range(interior.left(), interior.right()+1)
                    for colour in (spin_image.pixelColor(x,y),)))
                QTest.mouseClick(spin, Qt.LeftButton, Qt.NoModifier, rect.center())
                values.append(spin.value())
            result.update(spinArrowPixels=pixels, spinValues=values, warnings=warnings)
            print(json.dumps(result))
            window.close()
        """)
        dark_palette = json.loads((ROOT / "source/dark-palettes.json").read_text())["Strawberry"]
        for radius, dark, palette, accent in ((28, False, PALETTE, "#FFFFFF"),
                                               (40, False, PALETTE, "#FFFFFF"),
                                               (40, True, dark_palette, "#000000")):
            with self.subTest(radius=radius, dark=dark):
                plan = adapter.build_launch_plan(self.entry, {"radius": radius, "accent": accent},
                    self.root / "private cache", dark=dark, palette=palette, environment=self.environment)
                run = subprocess.run([sys.executable, "-c", probe, plan["styleFile"]],
                    env={**os.environ, "QT_QPA_PLATFORM": "offscreen"}, capture_output=True, text=True, timeout=20)
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                self.assertEqual(run.stderr, "")
                result = json.loads(run.stdout)
                self.assertEqual(result["arguments"], ["Marshmallow Theme Test"])
                self.assertEqual(result["buttonCorner"], palette["window"].lower(), "large radii must still round a 48px control")
                self.assertEqual(result["buttonFill"], palette["card"].lower())
                self.assertEqual(result["focusPixel"], palette["ink"].lower(), "focus must remain visible with a white/black accent")
                self.assertTrue(all(pixels >= 4 for pixels in result["spinArrowPixels"]), result)
                self.assertEqual(result["spinValues"], [11, 10])
                self.assertEqual(result["warnings"], [])

    def test_missing_executable_cwd_and_unsafe_output_fail_before_generation(self):
        for changes in ({"Exec": "missing-application"}, {"Path": str(self.root / "missing")}, {"TryExec": "missing-runtime"}):
            previous = self.entry.copy()
            self.entry.update(changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.plan()
            self.entry = previous
        self.assertFalse((self.root / "private cache").exists())
        with self.assertRaises(ValueError):
            adapter.build_launch_plan(self.entry, {}, "relative-cache", dark=False, palette=PALETTE, environment=self.environment)
        with self.assertRaises(ValueError):
            adapter.build_launch_plan(self.entry, {"engine": "gtk3"}, self.root / "bad:cache", dark=False, palette=PALETTE, environment=self.environment)

    def test_resolved_wrapper_and_cache_symlink_escape_are_rejected(self):
        wrapper = self.bin / "disguised-app"
        wrapper.symlink_to("/bin/sh")
        self.entry["Exec"] = "disguised-app"
        with self.assertRaises(adapter.EntryError) as error:
            self.plan()
        self.assertEqual(error.exception.code, "launch-wrapper")
        self.entry["Exec"] = "sample-app"
        plan = self.plan({"engine": "gtk3"})
        data_root = Path(plan["env"]["XDG_DATA_DIRS"].split(os.pathsep)[0])
        shutil.rmtree(data_root / "themes")
        outside = self.root / "outside"
        outside.mkdir()
        (data_root / "themes").symlink_to(outside)
        with self.assertRaises(ValueError):
            self.plan({"engine": "gtk3"})
        self.assertEqual(list(outside.iterdir()), [], "no directories or files are created through an escaping symlink")


if __name__ == "__main__":
    unittest.main()
