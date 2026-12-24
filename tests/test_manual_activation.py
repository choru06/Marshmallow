#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Cold menu activation in generated, autostart-off, headless Wayland logins."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

from manual_activation_drawer import prepare
from test_startup_activation import DAEMON, ROOT, WAYLAND_SERVICE, WINDOW, generate


APP_ID = "org.example.MallowManual"
DISPLAY = "wayland-manual"
SENTINEL = "wayland-existing-bus"


class ManualActivationTests(unittest.TestCase):
    def test_private(self):
        self.check_login("private")

    def test_inherit_without_address(self):
        self.check_login("inherit")

    def test_existing_bus_keeps_its_original_display(self):
        self.check_login("inherit", inherited=True)

    def check_login(self, policy, *, inherited=False):
        compositor = Path(os.environ.get("MARSHMALLOW_COMPOSITOR_BIN")
                          or ROOT / "compositor/target/debug/marshmallow-compositor").resolve()
        self.assertTrue(compositor.is_file(), f"Build marshmallow-compositor: {compositor}")
        self.assertTrue(DAEMON.is_file(), f"Build marshmallow-daemon: {DAEMON}")
        self.assertNotEqual(os.geteuid(), 0, "run as an unprivileged user")

        temp = tempfile.TemporaryDirectory(prefix="mm-manual-")
        self.addCleanup(temp.cleanup)
        home = Path(temp.name).resolve()
        tools = home / "bin"
        tools.mkdir()
        (home / "runtime").mkdir(mode=0o700)
        for tool in ("qs", "sh", "gio", "gapplication", "busctl", "dbus-run-session",
                     "dbus-daemon", "python3", "id", "dirname"):
            path = shutil.which(tool)
            self.assertIsNotNone(path, tool)
            (tools / tool).symlink_to(path)

        # Only substitute the hardware backend; keep the actual --spawn command
        # from the generated login, including the supervisor and shell guard.
        wrapper = tools / "marshmallow-compositor"
        wrapper.write_text("""#!/bin/sh
set -eu
while [ "$1" != --spawn ]; do shift; done
[ "$#" = 2 ]
exec """ + shlex.quote(str(compositor)) + """ --backend headless --no-autostart \\
    --socket """ + DISPLAY + """ --exit-after 12 "$@"
""")
        wrapper.chmod(0o700)
        fallback = tools / "manual-fallback"
        fallback.write_text('#!/bin/sh\necho Exec >> "$HOME/fallback-used"\n')
        fallback.chmod(0o700)
        desktop = home / f"data/applications/{APP_ID}.desktop"
        desktop.parent.mkdir(parents=True)
        desktop.write_text("[Desktop Entry]\nType=Application\nName=Manual activation\n"
                           "DBusActivatable=true\nExec=manual-fallback\n")

        # The activated service logs receipt and its actual display first.
        # Don't try to open a test window on a preserved foreign display, or
        # abort inside Qt when diagnosing a missing activation environment.
        service = home / "service.py"
        service.write_text(WAYLAND_SERVICE)
        (home / "window.py").write_text(
            f'import os\nif os.getenv("WAYLAND_DISPLAY") != {DISPLAY!r}: raise SystemExit(0)\n' + WINDOW)
        entry = home / f"data/dbus-1/services/{APP_ID}.service"
        entry.parent.mkdir(parents=True)
        qt = os.environ.get("MARSHMALLOW_QT_PYTHON") or sys.executable
        command = shlex.join(["/usr/bin/python3", "-B", str(service), APP_ID, qt])
        entry.write_text(f"[D-BUS Service]\nName={APP_ID}\nExec={command}\n")

        drawer = prepare(home)
        standalone = home / "companion-shell/standalone"
        standalone.mkdir(parents=True)
        for script in ("session_supervisor.py", "gesture.sh", "start.sh", "session_start_guard.py"):
            shutil.copy(ROOT / "companion-shell/standalone" / script, standalone)
        (standalone.parent / "start.sh").write_text("""#!/bin/sh
set -eu
[ "$1" = --run ]
[ -z "${MARSHMALLOW_STARTUP_APPS+x}" ] && [ -z "${MARSHMALLOW_PRIVATE_STARTUP_BUS+x}" ] || exit 1
[ ! -e "$HOME/events" ] && [ ! -e "$HOME/fallback-used" ] || exit 1
if [ -n "${MM_ORIGINAL_BUS:-}" ]; then [ "$DBUS_SESSION_BUS_ADDRESS" = "$MM_ORIGINAL_BUS" ]; fi
exec qs --no-color --path """ + shlex.quote(str(drawer)) + """ > "$HOME/drawer.log" 2>&1
""")
        profile = generate("marshmallow", home / "profile", home, session_bus=policy, startup_apps=False)
        # Do not supply a display, a session bus or any desktop defaults from
        # the parent. The nondefault Wayland socket comes from the compositor.
        env = dict(HOME=str(home), PATH=str(tools), LANG="C.UTF-8", XDG_RUNTIME_DIR=str(home / "runtime"),
                   XDG_DATA_HOME=str(home / "data"), XDG_DATA_DIRS=str(home / "share"),
                   XDG_CONFIG_DIRS=str(home / "defaults"), XDG_CACHE_HOME=str(home / "cache"),
                   DBUS_SYSTEM_BUS_ADDRESS="disabled:", GIO_USE_VFS="local", NO_AT_BRIDGE="1",
                   QT_QPA_PLATFORM="wayland", QT_QUICK_BACKEND="software", LIBGL_ALWAYS_SOFTWARE="1",
                   MARSHMALLOW_DAEMON=str(DAEMON), MM_MANUAL_APP_ID=APP_ID, MM_MANUAL_DISPLAY=DISPLAY)
        argv = [profile / "login.sh"]
        if inherited:
            # Give the outer disposable bus a sentinel, never the test socket.
            # The generated login sees its address but no graphics variables.
            env["WAYLAND_DISPLAY"] = SENTINEL
            argv = ["dbus-run-session", "--", "/bin/sh", "-ec",
                    'export MM_ORIGINAL_BUS="$DBUS_SESSION_BUS_ADDRESS"; unset WAYLAND_DISPLAY; exec "$1"',
                    "sh", *argv]
        result = subprocess.run(argv, env=env, cwd=home, capture_output=True, text=True, timeout=30)
        log = home / "drawer.log"
        output = log.read_text() if log.exists() else ""
        events = home / "events"
        rows = [json.loads(line) for line in events.read_text().splitlines()] if events.exists() else []
        details = f"events={rows!r}\n{result.stdout}{result.stderr}{output}"
        self.assertEqual(result.returncode, 0, details)
        self.assertFalse((home / "fallback-used").exists(), details)
        self.assertEqual(output.count("qml: MM_MANUAL_DISPATCH"), 1, details)
        self.assertNotIn("MM_MANUAL_FAIL", output, details)
        expected = [["Activate", APP_ID, SENTINEL if inherited else DISPLAY, []]]
        if not inherited:
            expected.append(["Window", "wayland", True])
        self.assertEqual(rows, expected, details)
        self.assertEqual(output.count("qml: MM_MANUAL_ACCEPTED"), 1, details)


if __name__ == "__main__":
    unittest.main()
