# SPDX-License-Identifier: MIT
"""Exercise the real Gio transport against a fake portal on a disposable bus."""
import os
import base64
import json
import tempfile
from pathlib import Path
import subprocess
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "companion-shell/portal_picker.py"
PORTAL = "org.freedesktop.portal.Desktop"
DESKTOP = "/org/freedesktop/portal/desktop"
CHOOSER = "org.freedesktop.portal.FileChooser"
REQUEST = "org.freedesktop.portal.Request"
BUS = "org.freedesktop.DBus"
BUS_PATH = "/org/freedesktop/DBus"
XML = """
<node>
  <interface name="org.freedesktop.portal.FileChooser">
    <property name="version" type="u" access="read"/>
    <method name="OpenFile">
      <arg type="s" direction="in"/>
      <arg type="s" direction="in"/>
      <arg type="a{sv}" direction="in"/>
      <arg type="o" direction="out"/>
    </method>
  </interface>
  <interface name="org.freedesktop.portal.Screenshot">
    <property name="version" type="u" access="read"/>
    <method name="Screenshot">
      <arg type="s" direction="in"/>
      <arg type="a{sv}" direction="in"/>
      <arg type="o" direction="out"/>
    </method>
  </interface>
</node>
"""


class PortalBusTest(unittest.TestCase):
    def test_immediate_response_and_cancel_on_real_bus(self):
        from gi.repository import Gio, GLib

        connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        owned = connection.call_sync(BUS, BUS_PATH, BUS, "RequestName",
                                     GLib.Variant("(su)", (PORTAL, 4)),
                                     GLib.VariantType("(u)"), Gio.DBusCallFlags.NO_AUTO_START,
                                     2000, None).unpack()
        self.assertEqual(owned, (1,))
        requests = []
        answers = iter((0, 1))

        def get_property(_conn, _sender, _path, _iface, name):
            return GLib.Variant("u", 4) if name == "version" else None

        def method(conn, sender, _path, _iface, name, params, invocation):
            parent, title, options = params.unpack()
            token = options["handle_token"]
            path = DESKTOP + "/request/" + sender[1:].replace(".", "_") + "/" + token
            requests.append((name, parent, title, options))
            code = next(answers)
            results = {"uris": GLib.Variant("as", ["file:///tmp/photo%20with%20spaces.png"])} if code == 0 else {}
            # Deliberately emit the response before returning the handle.
            conn.emit_signal(sender, path, REQUEST, "Response", GLib.Variant("(ua{sv})", (code, results)))
            invocation.return_value(GLib.Variant("(o)", (path,)))

        info = Gio.DBusNodeInfo.new_for_xml(XML)
        registration = connection.register_object(DESKTOP, info.interfaces[0], method, get_property, None)
        try:
            for expected in (0, 1):
                # No PATH fallback can open a real dialog in this test.
                child = subprocess.Popen([sys.executable, "-B", str(HELPER), "wallpaper"],
                                         env={**os.environ, "PATH": "/nonexistent"},
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                loop = GLib.MainLoop()
                deadline = time.monotonic() + 8

                def poll_child():
                    if child.poll() is not None:
                        loop.quit()
                        return False
                    if time.monotonic() >= deadline:
                        child.kill()
                        loop.quit()
                        return False
                    return True

                GLib.timeout_add(20, poll_child)
                loop.run()
                stdout, stderr = child.communicate(timeout=2)
                self.assertEqual(child.returncode, expected, stderr)
                self.assertEqual(stdout, "/tmp/photo with spaces.png\n" if expected == 0 else "")
            self.assertEqual(len(requests), 2)
            for name, parent, title, options in requests:
                self.assertEqual((name, parent, title), ("OpenFile", "", "바탕화면 사진"))
                self.assertFalse(options["multiple"])
                self.assertIn((0, "*.svg"), options["filters"][0][1])
            self.assertNotEqual(requests[0][3]["handle_token"], requests[1][3]["handle_token"])
        finally:
            connection.unregister_object(registration)
            connection.call_sync(BUS, BUS_PATH, BUS, "ReleaseName",
                                 GLib.Variant("(s)", (PORTAL,)), GLib.VariantType("(u)"),
                                 Gio.DBusCallFlags.NO_AUTO_START, 2000, None)

    def test_screenshot_cli_copies_result_and_handles_cancel(self):
        from gi.repository import Gio, GLib

        connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        owned = connection.call_sync(BUS, BUS_PATH, BUS, "RequestName",
                                     GLib.Variant("(su)", (PORTAL, 4)),
                                     GLib.VariantType("(u)"), Gio.DBusCallFlags.NO_AUTO_START,
                                     2000, None).unpack()
        self.assertEqual(owned, (1,))
        temp = tempfile.TemporaryDirectory(prefix="mm-portal-screenshot-")
        self.addCleanup(temp.cleanup)
        home = Path(temp.name)
        source = home / "portal image.png"
        png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jWZkAAAAASUVORK5CYII=")
        source.write_bytes(png)
        requests = []
        answers = iter((0, 1))

        def get_property(_conn, _sender, _path, _iface, name):
            return GLib.Variant("u", 2) if name == "version" else None

        def method(conn, sender, _path, _iface, name, params, invocation):
            parent, options = params.unpack()
            path = DESKTOP + "/request/" + sender[1:].replace(".", "_") + "/" + options["handle_token"]
            requests.append((name, parent, options))
            code = next(answers)
            results = {"uri": GLib.Variant("s", source.as_uri())} if code == 0 else {}
            conn.emit_signal(sender, path, REQUEST, "Response", GLib.Variant("(ua{sv})", (code, results)))
            invocation.return_value(GLib.Variant("(o)", (path,)))

        info = Gio.DBusNodeInfo.new_for_xml(XML)
        registration = connection.register_object(DESKTOP, info.interfaces[1], method, get_property, None)
        try:
            for index in range(2):
                child = subprocess.Popen([sys.executable, "-B", str(ROOT / "companion-shell/capture.py"), "capture-portal"],
                                         env={**os.environ, "PATH": "/nonexistent", "HOME": str(home),
                                              "MARSHMALLOW_STANDALONE": "1", "MARSHMALLOW_CAPTURE_BACKEND": "portal"},
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                loop = GLib.MainLoop()
                deadline = time.monotonic() + 8

                def poll_child():
                    if child.poll() is not None:
                        loop.quit()
                        return False
                    if time.monotonic() >= deadline:
                        child.kill()
                        loop.quit()
                        return False
                    return True

                GLib.timeout_add(20, poll_child)
                loop.run()
                stdout, stderr = child.communicate(timeout=2)
                self.assertEqual(child.returncode, 0, stderr)
                result = json.loads(stdout)
                if index == 0:
                    self.assertTrue(result["ok"], result)
                    path = Path(result["value"]["path"])
                    self.assertEqual(path.read_bytes(), png)
                    self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                else:
                    self.assertTrue(result["cancelled"], result)
                self.assertEqual(source.read_bytes(), png)
            self.assertEqual(len(requests), 2)
            for name, parent, options in requests:
                self.assertEqual((name, parent), ("Screenshot", ""))
                self.assertTrue(options["interactive"])
                self.assertNotIn("target", options)
            self.assertEqual(len(list((home / "Pictures/Screenshots").iterdir())), 1)
        finally:
            connection.unregister_object(registration)
            connection.call_sync(BUS, BUS_PATH, BUS, "ReleaseName",
                                 GLib.Variant("(s)", (PORTAL,)), GLib.VariantType("(u)"),
                                 Gio.DBusCallFlags.NO_AUTO_START, 2000, None)


if __name__ == "__main__":
    # Always create our own bus before claiming a well-known desktop name.
    if sys.argv[1:] == ["--private-bus"]:
        unittest.main(argv=[sys.argv[0]])
    elif sys.argv[1:]:
        sys.exit(2)
    else:
        sys.exit(subprocess.run(["dbus-run-session", "--", sys.executable, "-B",
                                 str(Path(__file__).resolve()), "--private-bus"],
                                timeout=30).returncode)
