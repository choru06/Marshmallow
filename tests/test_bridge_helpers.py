#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""bridge.py with fake device tools: slow or broken CLIs still give one JSON reply."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = ROOT / "companion-shell/bridge.py"


def fake(folder, name, body):
    path = folder / name
    path.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
    path.chmod(0o755)


class BridgeHelperTests(unittest.TestCase):
    def run_bridge(self, tools, *args):
        with tempfile.TemporaryDirectory() as folder:
            bin_dir = Path(folder) / "bin"
            bin_dir.mkdir()
            for name, body in tools.items():
                fake(bin_dir, name, body)
            env = {"PATH": str(bin_dir), "HOME": folder, "XDG_CONFIG_HOME": folder, "LANG": "C"}
            started = time.monotonic()
            result = subprocess.run([sys.executable, "-B", str(BRIDGE), *args], env=env,
                                    capture_output=True, text=True, timeout=30)
            return result, time.monotonic() - started

    def test_slow_tools_are_probed_side_by_side(self):
        # Two tools that each take 3 s: sequential probing took 6 s or more.
        tools = {
            "bluetoothctl": "/usr/bin/sleep 3; echo '\tPowered: yes'",
            "nmcli": "case \"$*\" in *radio*) echo enabled:enabled;; *) /usr/bin/sleep 3; echo 'wifi:connected:집 와이파이';; esac",
            "wpctl": "echo 'Volume: 0.40 [MUTED]'",
        }
        result, elapsed = self.run_bridge(tools, "status")
        reply = json.loads(result.stdout)
        self.assertTrue(reply["ok"], result.stderr)
        self.assertEqual(reply["value"]["sound"], {"value": 40, "muted": True})
        self.assertEqual(reply["value"]["bluetooth"], {"enabled": True})
        self.assertEqual(reply["value"]["wifi"], {"enabled": True, "name": "집 와이파이"})
        self.assertLess(elapsed, 5.5, "slow probes overlap instead of adding up")

    def test_missing_tools_report_null_not_failure(self):
        result, _ = self.run_bridge({}, "status")
        reply = json.loads(result.stdout)
        self.assertTrue(reply["ok"])
        for key in ("sound", "brightness", "wifi", "bluetooth", "dnd"):
            self.assertIsNone(reply["value"][key], key)

    def test_notifier_refusal_keeps_its_user_facing_reason_in_cli_reply(self):
        response = json.dumps({"type": "s", "data": [json.dumps({"status": "unmanaged", "removed": 0, "unmanaged": 1, "panels": 0})]})
        tools = {
            "busctl": "case \"$3\" in status) echo 'Comm=plasmashell';; *) printf '%s\\n' '" + response + "';; esac",
            "systemctl": "case \"$*\" in *is-active*) echo active;; *) exit 99;; esac",
        }
        result, _ = self.run_bridge(tools, "notifier", "shell")
        reply = json.loads(result.stdout)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(reply["error"], "plasma-user-widget")
        self.assertFalse(reply["ok"])
        self.assertIn("위젯과 설정을 지키기", reply["message"])

    def test_unexpected_errors_still_reply_with_json(self):
        # Any exception type outside the expected list used to end in a bare
        # traceback; force one (TypeError) through the real entry point.
        code = ("import runpy, sys; sys.argv = ['bridge.py', 'status'];"
                "import concurrent.futures as f;"
                "f.ThreadPoolExecutor = None;"
                f"runpy.run_path({str(BRIDGE)!r}, run_name='__main__')")
        with tempfile.TemporaryDirectory() as folder:
            result = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True,
                                    env={"PATH": folder, "HOME": folder}, timeout=30)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout), {"ok": False, "error": "internal"})

    def bridge(self, tools, *args, env=None):
        """Run with logging fakes; returns (reply, [argv of every fake call])."""
        with tempfile.TemporaryDirectory() as folder:
            bin_dir = Path(folder) / "bin"
            bin_dir.mkdir()
            log = Path(folder) / "calls"
            for name, body in tools.items():
                fake(bin_dir, name, f'printf "%s\\n" "{name} $*" >> "{log}"\n' + body)
            environment = {"PATH": str(bin_dir), "HOME": folder, "XDG_CONFIG_HOME": folder, "LANG": "C",
                           **(env or {})}
            result = subprocess.run([sys.executable, "-B", str(BRIDGE), *args], env=environment,
                                    capture_output=True, text=True, timeout=30)
            calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
            return json.loads(result.stdout), calls

    def test_failed_dnd_read_is_unknown_not_off(self):
        writer = {"kwriteconfig6": "exit 0"}
        for body, expected in (("exit 1", None), ("exit 0", {"enabled": False}),
                               ("echo 2999,1,1,0,0,0", {"enabled": True}), ("echo 2001,1,1,0,0,0", {"enabled": False})):
            with self.subTest(body=body):
                reply, _ = self.bridge({"kreadconfig6": body, **writer}, "glance")
                self.assertEqual(reply["value"]["dnd"], expected)

    def test_wifi_needs_hardware_and_reads_every_connected_state(self):
        def nmcli(radio, devices):
            return f'case "$*" in *radio*) echo {radio};; *) printf "%s\\n" {devices};; esac'
        cases = (
            (nmcli("enabled:enabled", "'lo:connected (externally):lo'"), None),
            (nmcli("missing:enabled", "'wifi:disconnected:'"), None),
            (nmcli("enabled:enabled", "'wifi:connected (externally):Home\\:5G'"), {"enabled": True, "name": "Home:5G"}),
            (nmcli("enabled:disabled", "'wifi:unavailable:'"), {"enabled": False, "name": ""}),
            (nmcli("disabled:enabled", "'wifi:unavailable:'"), {"enabled": False, "name": ""}),
        )
        for body, expected in cases:
            with self.subTest(body=body):
                reply, _ = self.bridge({"nmcli": body}, "glance")
                self.assertEqual(reply["value"]["wifi"], expected)

    def test_dead_capture_command_is_gone(self):
        reply, calls = self.bridge({"spectacle": "exit 0"}, "capture")
        self.assertEqual(reply, {"ok": False, "error": "ValueError"})
        self.assertEqual(calls, [])

    def test_lock_uses_the_session_id_then_the_screensaver(self):
        failing_bare = 'case "$*" in "lock-session") exit 1;; esac; exit 0'
        reply, calls = self.bridge({"loginctl": failing_bare, "busctl": "exit 0"}, "session", "lock",
                                   env={"XDG_SESSION_ID": "3"})
        self.assertTrue(reply["ok"])
        self.assertEqual(calls, ["loginctl lock-session 3"])
        reply, calls = self.bridge({"loginctl": failing_bare, "busctl": "exit 0"}, "session", "lock")
        self.assertTrue(reply["ok"])
        self.assertEqual(calls, ["busctl --user call org.freedesktop.ScreenSaver /ScreenSaver "
                                 "org.freedesktop.ScreenSaver Lock"])
        reply, calls = self.bridge({"loginctl": failing_bare, "busctl": "exit 1"}, "session", "lock")
        self.assertFalse(reply["ok"])
        self.assertEqual(calls[-1], "loginctl lock-session")

    def test_brightness_drives_the_backlight_kde_would_pick(self):
        listing = "printf '%s\\n' 'mm_test_video0,backlight,5,50%,10' 'mm_test_backlight,backlight,300,30%,1000'"
        body = f'case "$*" in *-l*) {listing};; *-m*) echo "${{2}},backlight,300,30%,1000";; esac'
        reply, calls = self.bridge({"brightnessctl": body}, "brightness", "40")
        self.assertTrue(reply["ok"])
        # /sys/class/backlight is not faked: without type files the listing order decides.
        sets = [call for call in calls if " set " in call]
        self.assertEqual(sets, ["brightnessctl -q -d mm_test_video0 set 40%"])
        import importlib.util
        spec = importlib.util.spec_from_file_location("bridge_backlight", BRIDGE)
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        with tempfile.TemporaryDirectory() as folder:
            for name, kind in (("acpi_video0", "raw"), ("intel_backlight", "firmware")):
                (Path(folder) / name).mkdir()
                (Path(folder) / name / "type").write_text(kind + "\n")
            from unittest import mock
            with mock.patch.object(bridge, "SYS_BACKLIGHT", Path(folder)), mock.patch.object(
                    bridge, "quiet", return_value="acpi_video0,backlight,5,50%,10\nintel_backlight,backlight,300,30%,1000\n"):
                self.assertEqual(bridge.backlight_device(), "intel_backlight")

    def test_bluetooth_that_stays_off_is_reported(self):
        blocked = ('case "$1" in power) echo "Failed to set power on: org.bluez.Error.Blocked"; exit 0;; '
                   'show) printf "\\tPowered: no\\n";; esac')
        reply, _ = self.bridge({"bluetoothctl": blocked}, "bluetooth", "on")
        self.assertEqual(reply["error"], "bluetooth-blocked")
        self.assertIn("블루투스", reply["message"])
        working = 'case "$1" in show) printf "\\tPowered: yes\\n";; esac'
        reply, _ = self.bridge({"bluetoothctl": working}, "bluetooth", "on")
        self.assertTrue(reply["ok"])
        self.assertEqual(reply["value"]["bluetooth"], {"enabled": True})

    def test_relative_xdg_config_is_ignored_like_qt_does(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / ".config").mkdir()
            (Path(folder) / ".config/marshmallow-touch.json").write_text('{"shellNotifications": true}')
            code = ("import importlib.util, sys;"
                    f"spec = importlib.util.spec_from_file_location('b', {str(BRIDGE)!r});"
                    "b = importlib.util.module_from_spec(spec); spec.loader.exec_module(b);"
                    "print(b.shell_notifications())")
            result = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True,
                                    cwd=folder, env={"HOME": folder, "XDG_CONFIG_HOME": "relative"}, timeout=30)
            self.assertEqual(result.stdout.strip(), "True", result.stderr)

    def test_activate_validates_with_one_kwin_call(self):
        window = "0_{11111111-1111-1111-1111-111111111111}"
        present = ('case "$*" in *getWindowInfo*) echo \'{"type":"a{sv}","data":[{"caption":{"type":"s","data":"x"}}]}\';; '
                   '*) echo \'{"type":"","data":[]}\';; esac')
        reply, calls = self.bridge({"busctl": present}, "activate", window)
        self.assertTrue(reply["ok"])
        self.assertEqual(len(calls), 2)
        self.assertIn("getWindowInfo", calls[0])
        self.assertIn("Run", calls[1])
        gone = 'echo \'{"type":"a{sv}","data":[{}]}\''
        reply, calls = self.bridge({"busctl": gone}, "close", window)
        self.assertEqual(reply["error"], "window-closed")
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
