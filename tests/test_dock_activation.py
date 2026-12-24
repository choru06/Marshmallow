#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Launch a pin cold, then refocus it in a generated standalone Wayland login."""
from collections import Counter
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest

from dock_activation_stage import prepare
from test_startup_activation import DAEMON, ROOT, generate


APP_ID = "org.example.MallowDock"
DISPLAY = "wayland-dock"
RECENTS = ["org.example.Before"]


class DockLoginFixture(unittest.TestCase):
    """Shared private Wayland login; each test supplies its own pin and driver."""

    @contextmanager
    def private_step(self, failure):
        # Native diagnostics and exceptions can include paths or ambient
        # runtime data. Report only the fixture stage and protocol counters.
        try:
            yield
        except subprocess.TimeoutExpired:
            raise AssertionError("isolated dock login timed out") from None
        except Exception:
            raise AssertionError(failure) from None

    def clean_fixture(self, temp):
        with self.private_step("temporary fixture cleanup failed"):
            temp.cleanup()

    def run_login(self, case=None):
        self.assertNotEqual(os.geteuid(), 0, "run as an unprivileged user")
        with self.private_step("could not locate native test binaries"):
            compositor = Path(os.environ.get("MARSHMALLOW_COMPOSITOR_BIN")
                              or ROOT / "compositor/target/debug/marshmallow-compositor").resolve()
            compositor_built = compositor.is_file()
            daemon_built = DAEMON.is_file()
        self.assertTrue(compositor_built, "build marshmallow-compositor")
        self.assertTrue(daemon_built, "build marshmallow-daemon")
        with self.private_step("could not create or configure the isolated dock fixture"):
            temp = tempfile.TemporaryDirectory(prefix="mm-dock-")
            self.addCleanup(self.clean_fixture, temp)
            home = Path(temp.name).resolve()
            profile, env, settings = self.prepare_login(home, compositor)
            if case is not None:
                env["MM_DOCK_CASE"] = case

        with self.private_step("could not start the isolated dock login"):
            result = subprocess.run([profile / "login.sh"], env=env, cwd=home,
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, timeout=40)
        return self.check_evidence(home, settings, result)

    def prepare_login(self, home, compositor):
        tools = home / "bin"
        tools.mkdir()
        (home / "runtime").mkdir(mode=0o700)
        for tool in ("qs", "sh", "gio", "gapplication", "busctl", "dbus-run-session",
                     "dbus-daemon", "python3", "id", "dirname"):
            path = shutil.which(tool)
            if path is None:
                raise FileNotFoundError(tool)
            (tools / tool).symlink_to(path)

        # Keep the generated --spawn command, supervisor and shell guard.
        # Only the compositor provides the nondefault socket to the shell.
        wrapper = tools / "marshmallow-compositor"
        wrapper.write_text("""#!/bin/sh
set -eu
while [ "$1" != --spawn ]; do shift; done
[ "$#" = 2 ]
exec """ + shlex.quote(str(compositor)) + """ --backend headless --no-autostart \\
    --socket """ + DISPLAY + """ --exit-after 20 "$@"
""")
        wrapper.chmod(0o700)

        desktop = home / f"data/applications/{APP_ID}.desktop"
        desktop.parent.mkdir(parents=True)
        self.install_target(home, tools, desktop)
        dock = prepare(home, self.driver)
        standalone = home / "companion-shell/standalone"
        standalone.mkdir(parents=True)
        for script in ("session_supervisor.py", "gesture.sh", "start.sh", "session_start_guard.py"):
            shutil.copy(ROOT / "companion-shell/standalone" / script, standalone)
        (standalone.parent / "start.sh").write_text("""#!/bin/sh
set -eu
[ "$1" = --run ]
[ -z "${MARSHMALLOW_STARTUP_APPS+x}" ] && [ -z "${MARSHMALLOW_PRIVATE_STARTUP_BUS+x}" ] || exit 1
[ ! -e "$HOME/events" ] && [ ! -e "$HOME/fallback-used" ] || exit 1
exec qs --no-color --path """ + shlex.quote(str(dock)) + """ > "$HOME/dock.log" 2>&1
""")
        profile = generate("marshmallow", home / "profile", home, session_bus="private", startup_apps=False)
        settings = profile / "config/marshmallow-touch.json"
        settings.write_text(json.dumps({"schemaVersion": 5, "pinnedApps": [APP_ID],
                                        "dockAutoHide": False, "recentApps": RECENTS}))
        # No display, desktop defaults or bus inherited from the test runner.
        env = dict(HOME=str(home), PATH=str(tools), LANG="C.UTF-8", XDG_RUNTIME_DIR=str(home / "runtime"),
                   XDG_DATA_HOME=str(home / "data"), XDG_DATA_DIRS=str(home / "share"),
                   XDG_CONFIG_DIRS=str(home / "defaults"), XDG_CACHE_HOME=str(home / "cache"),
                   DBUS_SYSTEM_BUS_ADDRESS="disabled:", GIO_USE_VFS="local", NO_AT_BRIDGE="1",
                   QT_QPA_PLATFORM="wayland", QT_QUICK_BACKEND="software", LIBGL_ALWAYS_SOFTWARE="1",
                   MARSHMALLOW_DAEMON=str(DAEMON), MM_DOCK_APP_ID=APP_ID, MM_DOCK_DISPLAY=DISPLAY)
        return profile, env, settings

    def check_evidence(self, home, settings, result):
        # Temporary Quickshell output is only inspected for fixed markers.
        # Never print its text, unexpected receipt data, or parser exceptions.
        with self.private_step("could not read isolated dock evidence"):
            log = home / "dock.log"
            output = log.read_text(errors="replace") if log.exists() else ""
            stages = [match[1] for line in output.splitlines()
                      if (match := self.marker.search(line.strip()))]
            failed = self.failure_marker in output
            fallback = (home / "fallback-used").exists()
            events = home / "events"
            raw = events.read_text() if events.exists() else ""
            saved = json.loads(settings.read_text())

        rows = []
        invalid = 0
        for line in raw.splitlines():
            try:
                event = json.loads(line)
            except (ValueError, RecursionError):
                invalid += 1
                continue
            if isinstance(event, str) and event in self.events:
                rows.append(event)
            else:
                invalid += 1
        counts = Counter(rows)
        details = ("stages=" + "/".join(stages) + "; "
                   + ", ".join(f"{event}={counts[event]}" for event in self.events)
                   + f"; malformed={invalid}; fail={int(failed)}; fallback={int(fallback)}")
        self.assertEqual(result.returncode, 0, details)
        self.assertFalse(fallback, details)
        self.assertFalse(failed, details)
        self.assertEqual(stages, list(self.stages), details)
        self.assertEqual(invalid, 0, details)
        self.assertTrue(isinstance(saved, dict) and saved.get("recentApps") == RECENTS,
                        "dock launch changed the isolated Recents sentinel")
        return rows, details


class DockActivationTests(DockLoginFixture):
    driver = "dock_activation.qml"
    failure_marker = "MM_DOCK_FAIL"
    events = ("Activate", "Window", "Decoy", "InvalidActivation", "InvalidWindow", "InvalidClient")
    stages = ("COLD", "SECOND", "REFOCUSED")
    marker = re.compile(r"(?:^|\s)qml: MM_DOCK_(COLD|SECOND|REFOCUSED)$")

    def install_target(self, home, tools, desktop):
        # Exec must resolve for desktop discovery, but neither click may use it.
        fallback = tools / "dock-fallback"
        fallback.write_text('#!/bin/sh\necho Exec >> "$HOME/fallback-used"\n')
        fallback.chmod(0o700)
        desktop.write_text("[Desktop Entry]\nType=Application\nName=Mallow Dock Target\n"
                           "DBusActivatable=true\nExec=dock-fallback\n")
        client = home / "dock_activation_client.py"
        shutil.copy(ROOT / "tests" / client.name, client)
        entry = home / f"data/dbus-1/services/{APP_ID}.service"
        entry.parent.mkdir(parents=True)
        command = shlex.join(["/usr/bin/python3", "-B", str(client), "--service"])
        entry.write_text(f"[D-BUS Service]\nName={APP_ID}\nExec={command}\n")

    def test_cold_then_refocus(self):
        rows, details = self.run_login()
        # Window exposure callbacks can race; Activate must precede both.
        self.assertTrue(rows[:1] == ["Activate"]
                        and Counter(rows[1:]) == {"Window": 1, "Decoy": 1}, details)


if __name__ == "__main__":
    unittest.main()
