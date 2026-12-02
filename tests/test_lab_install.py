#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run the installed app lab, a test-only executable, and its own uninstaller.

Every mutable path is below one temporary HOME/XDG fixture. The installed CLI is
intentionally invoked without -B and without Python bytecode environment flags:
its runtime imports must preserve the installer receipt and allow clean removal.
"""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[1]
APP_ID = "org.marshmallow.lab.install-fixture"
RUNTIME_FILES = (
    "apps/__init__.py", "apps/lab/__init__.py", "apps/lab/catalog.py", "apps/lab/cli.py",
    "apps/lab/icon_renderer.py", "apps/lab/manager.py", "apps/lab/storage.py", "apps/lab/theme_adapter.py",
    "source/palettes.json", "source/dark-palettes.json", "apps/gtk3/gtk.css.in",
    "companion-shell/app-icons/originals.py", "companion-shell/app-icons/AppIcons.qml",
    "companion-shell/app-launch/AppLauncher.qml", "companion-shell/AppLab.qml",
    "companion-shell/AppLabState.qml", "companion-shell/AppLabTransport.qml", "touch_session.py", "manage.py",
    "companion-shell/WeatherWidget.qml", "companion-shell/WeatherSettings.qml",
    *("data/plasma/wallpapers/org.marshmallow.lockscreen/contents/ui/weather/" + name
      for name in ("WeatherLogic.js", "WeatherProvider.qml", "WeatherScene.qml", "AnimatedWallpaper.qml", "VideoWallpaper.qml", "WallpaperMedia.js")),
)
SOURCE_ICON = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><path d="M8 8h48v48H8z" fill="#b42b39"/><circle cx="32" cy="32" r="12" fill="#fff"/></svg>'


class InstalledAppLabTests(unittest.TestCase):
    def test_installed_cli_launches_only_fixture_and_removes_cleanly(self):
        with tempfile.TemporaryDirectory(prefix="marshmallow-lab-install-") as directory:
            fixture = Path(directory).resolve()
            home, data, config, cache = (fixture / name for name in ("home", "xdg data", "xdg config", "xdg cache"))
            system, binary, working, runtime, records = (fixture / name for name in ("system-data", "bin", "working folder", "runtime", "records"))
            for path in (home, data, config, cache, system, binary, working, runtime, records):
                path.mkdir(mode=0o700)
            record_path = records / "launched.json"
            # Do not inherit host Python/XDG/D-Bus settings. In particular,
            # neither -B nor PYTHONDONTWRITEBYTECODE can hide bundle pollution.
            environment = {
                "HOME": str(home), "XDG_DATA_HOME": str(data), "XDG_CONFIG_HOME": str(config),
                "XDG_CACHE_HOME": str(cache), "XDG_DATA_DIRS": str(system), "XDG_STATE_HOME": str(fixture / "state"),
                "XDG_RUNTIME_DIR": str(runtime), "XDG_CURRENT_DESKTOP": "KDE", "LANG": "C.UTF-8",
                "PATH": str(binary) + os.pathsep + os.defpath, "PYTHONNOUSERSITE": "1",
                "MARSHMALLOW_LAB_TEST_RECORD": str(record_path), "MARSHMALLOW_LAB_TEST_SENTINEL": "fixture-parent",
                "GTK_THEME": "FixtureExistingTheme",
            }
            executable = binary / "marshmallow-lab-test-executable"
            # This is the only process an app-lab launch may select. It records
            # argv/env/cwd and exits; it does not open a GUI or execute an app.
            executable.write_text("#!/usr/bin/env python3\n" + "\n".join((
                "from pathlib import Path",
                "import json, os, sys",
                "target = Path(os.environ['MARSHMALLOW_LAB_TEST_RECORD'])",
                "keys = ('HOME', 'XDG_DATA_HOME', 'XDG_CONFIG_HOME', 'XDG_CACHE_HOME', 'XDG_DATA_DIRS', 'GTK_THEME', 'MARSHMALLOW_LAB_TEST_SENTINEL')",
                "result = {'argv': sys.argv, 'cwd': os.getcwd(), 'env': {key: os.environ.get(key) for key in keys}}",
                "temporary = target.with_suffix('.pending')",
                "temporary.write_text(json.dumps(result), encoding='utf-8')",
                "os.replace(temporary, target)",
                "",
            )), encoding="utf-8")
            executable.chmod(0o700)
            icon = fixture / "original.svg"
            icon.write_bytes(SOURCE_ICON)
            applications = data / "applications"
            applications.mkdir(mode=0o700)
            desktop = applications / (APP_ID + ".desktop")
            desktop.write_text(
                "[Desktop Entry]\nType=Application\nName=Installed Lab Fixture\n"
                "Exec=marshmallow-lab-test-executable --marker \"two words\" %F\n"
                "TryExec=marshmallow-lab-test-executable\nIcon=" + str(icon) + "\nPath=" + str(working) + "\n",
                encoding="utf-8",
            )
            personal_config = config / "preserved-user-settings.json"
            personal_config.write_text('{"keep":"personal choice"}\n', encoding="utf-8")
            originals = {path: path.read_bytes() for path in (icon, desktop, executable, personal_config)}

            def run(command, *, timeout=30):
                result = subprocess.run(command, env=environment, cwd=fixture, capture_output=True,
                                        text=True, encoding="utf-8", timeout=timeout)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                return result

            locations = ["--data-home", str(data), "--config-home", str(config)]
            run([sys.executable, str(ROOT / "touch_session.py"), "install", "--apply", *locations])
            installed = list((data / "marshmallow-touch").glob("*/apps/lab/cli.py"))
            self.assertEqual(len(installed), 1)
            cli = installed[0]
            bundle = cli.parents[2]
            for relative in RUNTIME_FILES:
                with self.subTest(installed_file=relative):
                    self.assertTrue((bundle / relative).is_file(), relative)
                    self.assertEqual((bundle / relative).read_bytes(), (ROOT / relative).read_bytes(), relative)
            self.assertEqual(list(bundle.rglob("__pycache__")), [])
            self.assertEqual(list(bundle.rglob("*.pyc")), [])

            def request(operation, **values):
                payload = {"op": operation, **values}
                # No -B: cli.py itself must suppress runtime bytecode writes.
                result = run([sys.executable, str(cli), "--request", json.dumps(payload)])
                self.assertEqual(result.stderr, "")
                self.assertEqual(len(result.stdout.splitlines()), 1, "the installed helper must emit one JSON response")
                response = json.loads(result.stdout)
                self.assertTrue(response.get("ok"), response)
                return response

            apps = request("list")["apps"]
            selected = next(app for app in apps if app["id"] == APP_ID)
            self.assertEqual(selected["name"], "Installed Lab Fixture")
            self.assertIn("qt", selected["allowedEngines"])
            profile = {"engine": "qt", "flavour": "Mint", "appearance": "dark", "accent": "#246b57", "radius": 22}
            previews = request("preview-icons", appId=APP_ID, profile=profile, dark=False)["previews"]
            self.assertEqual([item["style"] for item in previews], ["badge", "engraved", "monogram"])
            self.assertTrue(all(item["available"] for item in previews))
            self.assertFalse(record_path.exists(), "listing and previews must never launch the fixture")
            result = request("apply-icon", appId=APP_ID, token=previews[0]["token"])
            applied = Path(unquote(urlsplit(result["iconOverride"]).path))
            self.assertTrue(applied.is_relative_to(data / "marshmallow/app-lab"))
            self.assertTrue(applied.is_file())
            result = request("save-profile", appId=APP_ID, profile=profile, dark=False)
            self.assertEqual(result["profile"]["radius"], 22)
            self.assertEqual(result["profile"]["accent"], "#246B57")
            self.assertFalse(record_path.exists(), "applying icons and saving a profile must not launch the fixture")

            # Omitting profile proves a separate installed helper process reads
            # committed settings instead of using the earlier caller's draft.
            request("launch", appId=APP_ID, dark=False)
            deadline = time.monotonic() + 5
            while not record_path.is_file() and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertTrue(record_path.is_file(), "the test executable did not record its launch")
            launch = json.loads(record_path.read_text(encoding="utf-8"))
            self.assertEqual(launch["argv"][0], str(executable))
            self.assertEqual(launch["argv"][1], "-stylesheet")
            self.assertEqual(launch["argv"][3:], ["--marker", "two words"])
            self.assertEqual(launch["cwd"], str(working))
            for key, value in launch["env"].items():
                self.assertEqual(value, environment[key], key)
            stylesheet = Path(launch["argv"][2])
            self.assertTrue(stylesheet.is_relative_to(cache / "marshmallow/app-lab/themes"))
            css = stylesheet.read_text(encoding="utf-8")
            palette = json.loads((bundle / "source/dark-palettes.json").read_text(encoding="utf-8"))["Mint"]
            self.assertIn(palette["window"].upper(), css)
            self.assertIn("#246B57", css)
            self.assertIn("22px", css)
            self.assertNotIn("%F", launch["argv"])

            # The helper ran normally, without interpreter flags or an inherited
            # bytecode redirect. A pristine receipt is also checked by remove.
            self.assertEqual(list(bundle.rglob("__pycache__")), [])
            self.assertEqual(list(bundle.rglob("*.pyc")), [])
            self.assertEqual(list(bundle.rglob("*.pyo")), [])
            state_path = data / "marshmallow/app-lab/state.json"
            saved_state = state_path.read_bytes()
            saved_icon = applied.read_bytes()
            committed = json.loads(saved_state)
            self.assertIn(APP_ID, committed["icons"])
            self.assertEqual(committed["profiles"][APP_ID]["flavour"], "Mint")
            self.assertEqual(state_path.stat().st_mode & 0o777, 0o600)

            # Use the installed remover, too: deleting its own bundle must leave
            # personal app-lab state and every synthetic source file untouched.
            run([sys.executable, str(bundle / "touch_session.py"), "remove", "--apply", *locations])
            self.assertFalse(bundle.exists())
            self.assertEqual(state_path.read_bytes(), saved_state)
            self.assertEqual(applied.read_bytes(), saved_icon)
            self.assertEqual(stylesheet.read_text(encoding="utf-8"), css)
            for path, before in originals.items():
                self.assertEqual(path.read_bytes(), before, str(path.relative_to(fixture)))
            self.assertFalse((config / "autostart/org.marshmallow.touch.desktop").exists())


if __name__ == "__main__":
    unittest.main()
