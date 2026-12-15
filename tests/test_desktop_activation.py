#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Click the drawer and dock offscreen; exercise the helper with and without a private bus."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
USER_DATA = "한글 앱"
PINNED = "pins/org.example.MallowPinned"
# Relative desktop filename (without suffix), with/without a fallback Exec.
FIXTURES = {"org.example.MallowActivation": True,
            "org.example.MallowActivationOnly": False,
            "tools/org.example.MallowNested": False,
            "vendor/org.example.MallowOverride": True,
            PINNED: True}


def run_clicks(home):
    from PySide6.QtCore import QObject, Slot
    from PySide6.QtQml import qmlRegisterType
    from PySide6.QtQuickTest import QUICK_TEST_MAIN
    from qml_fixtures import prepare_imports
    from shell_components import prepare_component

    if home != Path.home() or not home.name.startswith("mallow-dbus-"):
        raise RuntimeError("The Qt fixture requires an isolated test home")

    class DrawerIO(QObject):
        @Slot(result="QVariantList")
        def entries(self):
            return [{"tag": relative, "pinned": relative == PINNED, "appId": relative.replace("/", "-"),
                     "path": str(home / USER_DATA / "applications" / (relative + ".desktop")),
                     "rawExec": "fallback" if fallback else ""}
                    for relative, fallback in FIXTURES.items()]

        @Slot(result="QVariantMap")
        def files(self):
            # The FileView double receives both the winning and shadowed files.
            return {key: path.read_text() for path in home.glob("*/applications/**/*.desktop")
                    for key in (str(path), "file://" + str(path))}

        @Slot("QVariantList", result="QVariantMap")
        def run(self, command):
            # Only replace Quickshell.Io.Process, not the command or its JSON.
            if (len(command) != 4 or command[0] != "python3" or command[2] != "--request"
                    or Path(command[1]).resolve() != ROOT / "apps/lab/cli.py"):
                raise AssertionError(f"Unexpected helper: {command!r}")
            result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=12)
            return {"code": result.returncode, "output": result.stdout, "error": result.stderr}

    imports = prepare_imports(home / "imports")
    # The normal settings fixture has one text buffer; use the existing path-aware one.
    shutil.copytree(ROOT / "tests/qml/stubs/Quickshell/Io", imports / "Quickshell/Io", dirs_exist_ok=True)
    qmlRegisterType(DrawerIO, "ActivationFixture", 1, 0, "DrawerIO")
    qml = ROOT / "tests/qml"
    suite, _ = prepare_component(qml / "desktop_activation/tst_drawer.qml", home)
    # Use the dock suite's visual host without its icon and launcher doubles.
    shutil.copy2(qml / "dock-imports/Scope.qml", imports / "Quickshell")
    for filename in ("DockWindow.qml", "DockTestTheme.qml"):
        shutil.copy2(qml / "dock-stubs" / filename, home / "shell")
    return QUICK_TEST_MAIN("Marshmallow", [__file__, "-input", str(suite), "-import", str(imports)])


class DesktopActivationTests(unittest.TestCase):
    def test_drawer_and_dock_spawn_selected_argv_once(self):
        self.check_clicks(live=False)

    def test_fallback_exec_and_no_exec_both_activate(self):
        self.check_clicks(live=True)

    def check_clicks(self, *, live):
        from qml_test_result import inspect_result

        with tempfile.TemporaryDirectory(prefix="mallow-dbus-") as directory:
            home = Path(directory)
            applications = home / USER_DATA / "applications"
            services = home / USER_DATA / "dbus-1/services"
            system = home / "system/applications"
            runtime = home / "runtime"
            tools = home / "bin"
            services.mkdir(parents=True)
            system.mkdir(parents=True)
            runtime.mkdir(mode=0o700)
            tools.mkdir()
            # Direct execution must never mask a failed activation or run alongside it.
            fallback = tools / "fallback"
            fallback.write_text('#!/bin/sh\necho Exec >> "$HOME/fallback-used"\n')
            fallback.chmod(0o700)
            service_script = home / "fixture.py"
            service_script.write_text("""import sys
from pathlib import Path
from gi.repository import Gio

app = Gio.Application(application_id=sys.argv[1])
def on_activate(app):
    with (Path.home() / "activations").open("a") as output:
        print(app.get_application_id(), file=output)
app.connect("activate", on_activate)
sys.exit(app.run([sys.argv[0], "--gapplication-service"]))
""")
            entry = "[Desktop Entry]\nType=Application\nName=Activation fixture\nDBusActivatable=true\n"
            for relative, has_exec in FIXTURES.items():
                app_id = Path(relative).name
                (services / (app_id + ".service")).write_text(
                    f"[D-BUS Service]\nName={app_id}\nExec=/usr/bin/python3 {service_script} {app_id}\n")
                desktop = applications / (relative + ".desktop")
                desktop.parent.mkdir(parents=True, exist_ok=True)
                desktop.write_text(entry + ("Exec=fallback\n" if has_exec else ""))
            # Same flattened ID and Exec, different bus name. A flat-file lookup
            # alone would pick this lower-priority entry instead of the nested file.
            (system / "vendor-org.example.MallowOverride.desktop").write_text(entry + "Exec=fallback\n")
            env = {"HOME": str(home), "PATH": str(tools) + os.pathsep + os.defpath, "LANG": "C.UTF-8",
                   "XDG_DATA_HOME": str(home / USER_DATA), "XDG_DATA_DIRS": str(home / "system"),
                   "XDG_CACHE_HOME": str(home / "cache"), "XDG_RUNTIME_DIR": str(runtime),
                   "XDG_CURRENT_DESKTOP": "marshmallow", "GIO_USE_VFS": "local",
                   "QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software"}
            command = [sys.executable, "-B", str(Path(__file__).resolve()), "--clicks", str(home)]
            if live:
                command = ["dbus-run-session", "--", *command]
            else:
                # This separate test proves argv only, never D-Bus delivery.
                recorder = tools / "gapplication"
                recorder.write_text("""#!/usr/bin/python3
import json, sys
from pathlib import Path
with (Path.home() / "argv").open("a") as output:
    print(json.dumps(sys.argv[1:]), file=output)
""")
                recorder.chmod(0o700)
            result = subprocess.run(command, env=env, cwd=ROOT, capture_output=True, text=True, timeout=60)
            output = result.stdout + result.stderr
            self.assertEqual(inspect_result(result.returncode, output, ["DesktopActivation::test_click"]), [], output)
            self.assertFalse((home / "fallback-used").exists(), output)
            expected = [Path(relative).name for relative in FIXTURES]
            log = home / ("activations" if live else "argv")
            self.assertTrue(log.is_file(), output)
            events = log.read_text().splitlines()
            if live:
                self.assertCountEqual(events, expected, output)
            else:
                self.assertCountEqual([json.loads(row) for row in events],
                                      [["launch", name] for name in expected], output)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--clicks":
        sys.exit(run_clicks(Path(sys.argv[2])))
    unittest.main()
