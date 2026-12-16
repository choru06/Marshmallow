#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Drive only a private nested compositor. No real login, power or logout service."""
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import shutil
import socketserver
import subprocess
import tempfile
import threading
import time
import unittest

from folder_nested import ROOT, prepare, running
from folder_nested_input import start_display


# No terminate, suspend or power methods: only the read-only lifecycle snapshot
# needed by the shell. The system and user addresses point to the same island.
LOGIN = "org.freedesktop.login1"
MANAGER = "/org/freedesktop/login1"
SESSION = MANAGER + "/session/nested"
XML = """<node>
<interface name="org.freedesktop.login1.Manager">
 <method name="GetSessionByPID"><arg type="u" direction="in"/><arg type="o" direction="out"/></method>
 <property name="PreparingForSleep" type="b" access="read"/>
</interface>
<interface name="org.freedesktop.login1.Session">
 <property name="Active" type="b" access="read"/>
 <property name="Remote" type="b" access="read"/>
 <property name="LockedHint" type="b" access="read"/>
</interface>
</node>"""


@contextmanager
def recording_session(work):
    from gi.repository import Gio, GLib

    logouts = []

    class Supervisor(socketserver.StreamRequestHandler):
        def handle(self):
            self.request.settimeout(2)
            request = self.rfile.readline(32)
            if request == b"logout\n":
                logouts.append(request)
                self.wfile.write(b"accepted\n")
            elif request in (b"status\n", b"probe\n"):
                self.wfile.write(b"ready\n")
            else:
                self.wfile.write(b"denied\n")

    def get_session(conn, sender, path, interface, key, args, call):
        call.return_value(GLib.Variant("(o)", (SESSION,)))

    def prop(conn, sender, path, interface, key):
        return GLib.Variant("b", key == "Active")

    directory = work / "runtime/mm-session-test1234"
    directory.mkdir(mode=0o700)
    endpoint = str(directory / "control")
    with socketserver.UnixStreamServer(endpoint, Supervisor) as server, ExitStack() as stack:
        os.chmod(endpoint, 0o600)
        flags = Gio.DBusConnectionFlags
        conn = Gio.DBusConnection.new_for_address_sync(
            "unix:path=" + str(work / "bus"), flags.AUTHENTICATION_CLIENT | flags.MESSAGE_BUS_CONNECTION,
            None, None)
        conn.set_exit_on_close(False)
        stack.callback(conn.close_sync, None)
        info = Gio.DBusNodeInfo.new_for_xml(XML)
        conn.register_object(MANAGER, info.interfaces[0], get_session, prop, None)
        conn.register_object(SESSION, info.interfaces[1], None, prop, None)
        result = conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                "RequestName", GLib.Variant("(su)", (LOGIN, 4)), None,
                                Gio.DBusCallFlags.NO_AUTO_START, 2000, None)
        if result.unpack() != (1,):
            raise RuntimeError("private login fixture unavailable")
        loop = GLib.MainLoop()
        for run, stop in ((loop.run, loop.quit), (server.serve_forever, server.shutdown)):
            thread = threading.Thread(target=run, daemon=True)
            thread.start()
            stack.callback(thread.join, 2)
            stack.callback(stop)
        yield endpoint, logouts


class NestedQuitTests(unittest.TestCase):
    def test_confirm_cancel_timeout_and_shellless_emergency_exit(self):
        self.assertNotEqual(os.geteuid(), 0, "run as an unprivileged user")
        paths = {name: Path(shutil.which(name)).absolute() for name in ("qs", "sh", "gio", "busctl")}
        paths["marshmallow-compositor"] = ROOT / "compositor/target/debug/marshmallow-compositor"
        paths["marshmallow-daemon"] = ROOT / "companion-shell/standalone/rust/target/debug/marshmallow-daemon"
        with tempfile.TemporaryDirectory(prefix="mm-quit-", dir="/tmp") as tmp, ExitStack() as stack:
            work = Path(tmp)
            env, config, shell = prepare(work, paths, False)
            env["DBUS_SYSTEM_BUS_ADDRESS"] = env["DBUS_SESSION_BUS_ADDRESS"]
            compositor = env["MARSHMALLOW_COMPOSITOR_BIN"]
            conf = work / "bus.conf"
            conf.write_text(f'<busconfig><type>session</type><listen>{env["DBUS_SESSION_BUS_ADDRESS"]}</listen>'
                            '<auth>EXTERNAL</auth><policy context="default"><allow user="*"/><allow own="*"/>'
                            '<allow send_destination="*"/><allow receive_sender="*"/></policy></busconfig>')

            def wait(label, condition, timeout=25):
                end = time.monotonic() + timeout
                while time.monotonic() < end:
                    for proc in live:
                        self.assertIsNone(proc.poll(), "process stopped before " + label)
                    if condition():
                        return
                    time.sleep(.1)
                self.fail("missing witness: " + label)

            live = [stack.enter_context(running(work, env, "/usr/bin/dbus-daemon", "--nofork",
                                                "--config-file=" + str(conf)))]
            wait("isolated bus", (work / "bus").is_socket)
            endpoint, logouts = stack.enter_context(recording_session(work))
            env["MARSHMALLOW_SESSION_CONTROL"] = endpoint
            display = stack.enter_context(start_display())
            nested = stack.enter_context(running(work, {**env, **display.environment}, compositor,
                                                 "--backend", "winit", "--no-autostart",
                                                 "--socket", "mm-quit", "--config", config))
            live.append(nested)
            wait("Wayland socket", (work / "runtime/mm-quit").is_socket)
            env["WAYLAND_DISPLAY"] = "mm-quit"

            def workspace():
                row = json.loads(subprocess.check_output([compositor, "msg", "status"], cwd=work,
                                                         env=env, timeout=4))
                self.assertTrue(row["ok"] and row["socket"] == "mm-quit" and row["backend"] == "winit")
                return row["workspace"]

            def expect(state, timeout=8):
                def observed():
                    result = subprocess.run(["qs", "ipc", "--path", shell, "call", "marshmallow",
                                             "logoutPrompt"], env=env, cwd=work, capture_output=True,
                                            text=True, timeout=4)
                    return result.returncode == 0 and result.stdout.strip() == state
                wait("prompt " + state, observed, timeout)

            def key(step):
                display.session_key(nested, step)

            with running(work, env, "qs", "--path", shell) as qs:
                live.append(qs)
                expect("closed", timeout=25)
                self.assertEqual(workspace(), 1)
                for dismiss in ("escape", "activate", None):
                    started = time.monotonic()
                    key("prompt")
                    expect("cancel")
                    if dismiss:
                        key(dismiss)
                    expect("closed", timeout=8 if dismiss else 22)
                    elapsed = time.monotonic() - started
                    if dismiss:
                        self.assertLess(elapsed, 13, "expiry must not pass as a keyboard cancellation")
                    else:
                        self.assertGreater(elapsed, 12, "the untouched confirmation closed early")
                    self.assertEqual(logouts, [])
                    # New intentional presses are distinct from the native
                    # half-second repeat guard, including on fast CI hosts.
                    time.sleep(.75)
                key("prompt")
                expect("cancel")
                key("next")
                expect("confirm")
                self.assertEqual(logouts, [])
                key("activate")
                wait("one private logout request", lambda: len(logouts) == 1)
                expect("closed")
                live.remove(qs)

            # Only the disposable compositor is alive now. An actual workspace
            # transition after the ordinary chord proves it retained input.
            self.assertIsNotNone(qs.poll())
            time.sleep(.75)
            key("prompt")
            key("workspace")
            wait("shellless compositor input", lambda: workspace() == 2)
            key("emergency")
            self.assertEqual(nested.wait(timeout=8), 0)
            self.assertEqual(logouts, [b"logout\n"])


if __name__ == "__main__":
    unittest.main()
