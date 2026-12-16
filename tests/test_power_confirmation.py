#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run the built helper against a throwaway bus with only a recording login1."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

from gi.repository import Gio, GLib

DAEMON = Path(__file__).resolve().parents[1] / "companion-shell/standalone/rust/target/debug/marshmallow-daemon"
SERVICE = "org.freedesktop.login1"
MANAGER = "/org/freedesktop/login1"
SESSION = MANAGER + "/session/fixture"
BUS = "org.freedesktop.DBus"
XML = """<node>
<interface name="org.freedesktop.login1.Manager">
 <method name="GetSessionByPID"><arg type="u" direction="in"/><arg type="o" direction="out"/></method>
 <method name="ListInhibitors"><arg type="a(ssssuu)" direction="out"/></method>
 <method name="CanPowerOff"><arg type="s" direction="out"/></method>
 <method name="CanReboot"><arg type="s" direction="out"/></method>
 <method name="CanSuspend"><arg type="s" direction="out"/></method>
 <method name="PowerOff"><arg type="b" direction="in"/></method>
 <method name="Reboot"><arg type="b" direction="in"/></method>
</interface>
<interface name="org.freedesktop.login1.Session">
 <property name="Active" type="b" access="read"/>
 <property name="Remote" type="b" access="read"/>
</interface>
</node>"""


class PowerConfirmationTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(DAEMON.is_file(), "Build marshmallow-daemon first")
        temp = tempfile.TemporaryDirectory(prefix="mm-power-", dir="/tmp")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        address = "unix:path=" + str(self.home / "mock-bus")
        # No inherited bus addresses, service activation directories or executable PATH.
        self.env = {"HOME": temp.name, "LANG": "C.UTF-8", "PATH": str(self.home / "empty"),
                    "XDG_RUNTIME_DIR": temp.name, "MARSHMALLOW_STANDALONE": "1",
                    "MARSHMALLOW_COMPOSITOR": "marshmallow",
                    "DBUS_SYSTEM_BUS_ADDRESS": address, "DBUS_SESSION_BUS_ADDRESS": address}
        config = self.home / "mock.conf"
        config.write_text(f"""<busconfig>
          <type>session</type><listen>{address}</listen><auth>EXTERNAL</auth>
          <policy context="default"><allow user="*"/><allow own="*"/>
            <allow send_destination="*"/><allow receive_sender="*"/>
          </policy></busconfig>""")
        self.bus = subprocess.Popen(["/usr/bin/dbus-daemon", "--nofork", "--nopidfile",
                                     "--config-file=" + str(config)], env=self.env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(self.stop_bus)
        deadline = time.monotonic() + 3
        while not (self.home / "mock-bus").is_socket():
            if self.bus.poll() is not None or time.monotonic() >= deadline:
                self.fail("Private test bus did not start")
            time.sleep(0.01)
        flags = Gio.DBusConnectionFlags
        try:
            self.conn = Gio.DBusConnection.new_for_address_sync(
                address, flags.AUTHENTICATION_CLIENT | flags.MESSAGE_BUS_CONNECTION, None, None)
        except GLib.Error:
            self.fail("Private test bus unavailable")
        self.conn.set_exit_on_close(False)
        self.addCleanup(self.conn.close_sync, None)
        self.info = Gio.DBusNodeInfo.new_for_xml(XML)
        self.conn.register_object(MANAGER, self.info.interfaces[0], self.method, None, None)
        self.conn.register_object(SESSION, self.info.interfaces[1], None, self.prop, None)
        self.assertTrue(self.dbus("RequestName", "(su)", SERVICE, 4) == 1)
        self.can = {"CanPowerOff": "yes", "CanReboot": "yes", "CanSuspend": "no"}
        self.revoke_reboot_on_list = False
        self.rows = []
        self.events = []
        self.seen = []
        self.active = True
        # Witness routing through the fake manager before any checked invocation.
        caps = self.helper("capabilities")
        self.assertTrue({"reboot", "poweroff"} <= set(caps["session"]))
        self.assertTrue({"CanReboot", "CanPowerOff"} <= set(self.seen))
        self.assertFalse(self.events)

    def dbus(self, name, signature, *args):
        return self.conn.call_sync(BUS, "/org/freedesktop/DBus", BUS, name,
                                   GLib.Variant(signature, args), None,
                                   Gio.DBusCallFlags.NO_AUTO_START, 2000, None).unpack()[0]

    def stop_bus(self):
        if self.bus.poll() is None:
            self.bus.terminate()
            self.bus.wait(timeout=5)

    def prop(self, conn, sender, path, interface, key):
        return GLib.Variant("b", self.active if key == "Active" else False)

    def method(self, conn, sender, path, interface, key, args, call):
        self.seen.append(key)
        if key == "GetSessionByPID":
            call.return_value(GLib.Variant("(o)", (SESSION,)))
        elif key in self.can:
            call.return_value(GLib.Variant("(s)", (self.can[key],)))
        elif key == "ListInhibitors" and self.rows is not None:
            if self.revoke_reboot_on_list:
                self.can["CanReboot"] = "challenge"
            call.return_value(GLib.Variant("(a(ssssuu))", (self.rows,)))
        elif key in ("Reboot", "PowerOff"):
            # The only effect of either method: record its name and interactive flag.
            self.events.append((key, args.unpack()))
            call.return_value(GLib.Variant("()", ()))
        else:
            call.return_dbus_error("org.example.Unavailable", "Test service unavailable")

    def helper(self, *args, error=None):
        self.assertIsNone(self.bus.poll())
        self.assertTrue(self.dbus("GetNameOwner", "(s)", SERVICE) == self.conn.get_unique_name())
        self.seen.clear()
        with subprocess.Popen([DAEMON, "--helper", *args], cwd=self.home, env=self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as child:
            deadline = time.monotonic() + 15
            while child.poll() is None:
                if time.monotonic() >= deadline:
                    child.kill()
                    self.fail("Private helper did not respond")
                if not GLib.MainContext.default().iteration(False):
                    time.sleep(0.002)
            raw = child.stdout.read()
        self.assertTrue(child.returncode == (1 if error else 0), "Unexpected helper exit")
        try:
            reply = json.loads(raw)
        except (ValueError, UnicodeError):
            self.fail("Invalid helper reply")
        self.assertTrue(reply.get("ok") is (error is None) and reply.get("error") == error,
                        "Wrong helper disposition")
        return reply.get("value")

    def test_initial_block_is_visible_but_not_authorized(self):
        self.can.update(CanPowerOff="inhibitor-blocked", CanReboot="inhibited")
        caps = self.helper("capabilities")
        self.assertTrue(set(caps["sessionBlocked"]) == {"poweroff", "reboot"})
        self.assertFalse({"poweroff", "reboot"} & set(caps["session"]))
        for action in ("poweroff", "reboot"):
            value = self.helper("session-inhibitors", action)
            self.assertTrue(value["allowed"] is False and value["action"] == action)
        self.assertFalse(self.events)

    def test_late_block_keeps_reason_and_filters_unrelated_rows(self):
        self.assertTrue(self.helper("session-inhibitors", "reboot")["allowed"])
        self.rows = [("sleep", "Sleep", "Unrelated", "block", os.getuid(), 0),
                     ("shutdown", "Editor", "저장 중", "block", os.getuid(), 0),
                     ("shutdown", "Music", "Private reason", "block-weak",
                      1001 if os.getuid() != 1001 else 1002, 0)]
        value = self.helper("session", "reboot", "--check", error="power-inhibited")
        self.assertTrue("ListInhibitors" in self.seen and value["blocked"] is True)
        self.assertTrue(value["allowed"] is False and len(value["inhibitors"]) == 2)
        own, other = value["inhibitors"]
        self.assertTrue(own["who"] == "Editor" and own["why"] == "저장 중")
        self.assertTrue(other["holder"] == "other-user" and not {"uid", "pid", "why"} & other.keys())
        self.assertFalse(self.events)

    def test_missing_list_is_not_an_empty_list(self):
        self.rows = None
        self.helper("session-inhibitors", "reboot", error="inhibitors-unavailable")
        self.helper("session", "reboot", "--check", error="power-unchecked")
        self.assertFalse(self.events)

    def test_unknown_shutdown_guard_is_not_ignored(self):
        self.rows = [("sleep:shutdown", "Editor", "Busy", "unknown", os.getuid(), 0)]
        self.helper("session-inhibitors", "poweroff", error="inhibitors-unavailable")
        self.helper("session", "poweroff", "--check", error="power-unchecked")
        self.assertIn("ListInhibitors", self.seen)
        self.assertFalse(self.events)

    def test_permission_revoked_during_list_prevents_reboot(self):
        self.assertTrue(self.helper("session-inhibitors", "reboot")["allowed"])
        self.revoke_reboot_on_list = True
        self.helper("session", "reboot", "--check", error="power-unavailable")
        checks = [name for name in self.seen if name in ("CanReboot", "ListInhibitors")]
        self.assertEqual(checks, ["CanReboot", "ListInhibitors", "CanReboot"])
        self.assertFalse(self.events)

    def test_lost_permission_is_not_a_confirmation(self):
        self.assertTrue(self.helper("session-inhibitors", "poweroff")["allowed"])
        self.can["CanPowerOff"] = "challenge"
        self.helper("session", "poweroff", "--check", error="power-unavailable")
        self.assertFalse(self.events)

    def test_delay_is_distinct_and_allowed_request_is_recorded_once(self):
        self.rows = [("shutdown", "Sync", "정리 중", "delay", os.getuid(), 0)]
        value = self.helper("session-inhibitors", "poweroff")
        self.assertTrue(value["delayed"] and not value["blocked"] and value["allowed"])
        self.assertFalse(self.events)
        self.helper("session", "poweroff", "--check")
        self.assertTrue({"CanPowerOff", "ListInhibitors"} <= set(self.seen))
        self.assertTrue(self.events == [("PowerOff", (False,))], "Expected one non-interactive request")


if __name__ == "__main__":
    unittest.main()
