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
            "nmcli": "case \"$*\" in *radio*) echo enabled;; *) /usr/bin/sleep 3; echo 'wifi:connected:집 와이파이';; esac",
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
        response = json.dumps({"type": "s", "data": [json.dumps({"status": "unmanaged"})]})
        tools = {
            "busctl": "case \"$3\" in status) echo 'Comm=plasmashell';; *) printf '%s\\n' '" + response + "';; esac",
            "systemctl": "case \"$*\" in *is-active*) echo active;; *) exit 99;; esac",
        }
        result, _ = self.run_bridge(tools, "notifier", "shell")
        reply = json.loads(result.stdout)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(reply["error"], "notifier-unavailable")
        self.assertFalse(reply["ok"])
        self.assertIn("알림 위젯을 보존", reply["message"])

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


if __name__ == "__main__":
    unittest.main()
