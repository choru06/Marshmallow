#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Malformed service replies must not hide valid windows or report false success."""
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("bridge_protocol", ROOT / "companion-shell/bridge.py")
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)
FIRST = "0_{11111111-1111-1111-1111-111111111111}"
SECOND = "0_{22222222-2222-2222-2222-222222222222}"


class BridgeProtocolTests(unittest.TestCase):
    def reply(self, payload):
        with patch.object(bridge, "output", return_value=json.dumps(payload)):
            return bridge.dbus("service", "/path", "interface", "method")

    def test_rejects_invalid_dbus_envelopes(self):
        for payload in (None, 1, "text", [], {}, {"data": None}, {"data": "not a list"}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                self.reply(payload)

    def test_void_and_empty_dbus_replies_are_supported(self):
        self.assertIsNone(self.reply({"type": "", "data": []}))
        with patch.object(bridge, "output", return_value=""):
            self.assertIsNone(bridge.dbus("s", "/p", "i", "m"))

    def test_dbus_preserves_nested_response(self):
        rows = [[FIRST, "문서", "org.kde.kate"]]
        self.assertEqual(self.reply({"type": "a(sss)", "data": [rows]}), rows)

    def test_one_bad_window_does_not_hide_valid_windows(self):
        rows = [None, [], [FIRST], "not a row", [FIRST, 3, "icon"],
                [FIRST, "나 문서", "kate"], [FIRST, "duplicate", "kate"],
                ["not a UUID", "bad id", "icon"], [SECOND, "", ""],
                [SECOND, "가 파일", "dolphin"]]
        with patch.object(bridge, "dbus", return_value=rows):
            result = bridge.windows()
        self.assertEqual([row["id"] for row in result], [SECOND, FIRST])
        self.assertEqual([row["title"] for row in result], ["가 파일", "나 문서"])

    def test_invalid_window_collection_is_reported(self):
        for value in (None, {}, "windows"):
            with self.subTest(value=value), patch.object(bridge, "dbus", return_value=value):
                with self.assertRaises(ValueError):
                    bridge.windows()

    def test_missing_app_identity_is_optional(self):
        for value in (None, [], "not a map", {"desktopFile": {"data": None}}):
            with self.subTest(value=value), patch.object(bridge, "dbus", return_value=value):
                self.assertEqual(bridge.window_app_id(FIRST), "")

    def test_variant_app_identity_uses_desktop_filename(self):
        with patch.object(bridge, "dbus", return_value={
                "desktopFile": {"type": "s", "data": "/apps/org.kde.kate.desktop"}}):
            self.assertEqual(bridge.window_app_id(FIRST), "org.kde.kate")

    def test_shortcuts_filter_non_strings(self):
        with patch.object(bridge, "dbus", return_value=[None, "Overview", {}, "Show Desktop"]):
            self.assertEqual(bridge.shortcut_names(), ["Overview", "Show Desktop"])

    def test_invalid_shortcut_list_disables_only_shortcuts(self):
        for value in (None, {}, "Overview"):
            with self.subTest(value=value), patch.object(bridge, "dbus", return_value=value), \
                    patch.object(bridge, "pairing_available", return_value=False), \
                    patch.object(bridge.shutil, "which", return_value=None):
                capabilities = bridge.capabilities()
                self.assertEqual(capabilities["shortcuts"], [])
                self.assertEqual(capabilities["homeAction"], "")
                self.assertIn("notifications", capabilities)

    def test_home_never_invokes_a_shortcut_from_a_string_reply(self):
        with patch.object(bridge, "dbus", return_value="Show Desktop") as call:
            with self.assertRaises(ValueError):
                bridge.main(["home", ""])
            self.assertEqual(call.call_count, 1)

    def test_plasma_helper_failure_propagates(self):
        with tempfile.TemporaryDirectory() as folder:
            shell = Path(folder)
            (shell / "notification-center").mkdir()
            (shell / "notification-center/open_history.py").write_text("", encoding="utf-8")
            failure = subprocess.CalledProcessError(2, ["helper"])
            with patch.object(bridge, "SHELL_DIR", shell), \
                    patch.object(bridge.subprocess, "run", side_effect=failure) as run:
                with self.assertRaises(subprocess.CalledProcessError):
                    bridge.switch_notifier("plasma")
                self.assertTrue(run.call_args.kwargs["check"])

    def test_missing_notification_helper_is_reported(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(bridge, "SHELL_DIR", Path(folder)):
            with self.assertRaises(ValueError):
                bridge.switch_notifier("plasma")

    def test_failed_plasma_restart_is_not_reported_as_success(self):
        with patch.object(bridge, "notifier", return_value="plasma"), \
                patch.object(bridge, "dbus", return_value='{"status":"ready","removed":1}'), \
                patch.object(bridge, "quiet", return_value="active\n"), \
                patch.object(bridge.subprocess, "run", side_effect=subprocess.CalledProcessError(1, ["systemctl"])) as run:
            with self.assertRaises(subprocess.CalledProcessError):
                bridge.switch_notifier("shell")
            self.assertTrue(run.call_args.kwargs["check"])

    def test_unmanaged_widgets_and_panels_block_restart(self):
        for status in ("unmanaged", "panels"):
            with self.subTest(status=status), patch.object(bridge, "notifier", return_value="plasma"), \
                    patch.object(bridge, "quiet", return_value="active\n"), \
                    patch.object(bridge, "dbus", return_value=json.dumps({"status": status})), \
                    patch.object(bridge.subprocess, "run") as restart:
                with self.assertRaises(bridge.NotifierSwitchError):
                    bridge.switch_notifier("shell")
                restart.assert_not_called()

    def test_inactive_plasma_service_does_not_remove_widgets(self):
        with patch.object(bridge, "notifier", return_value="plasma"), \
                patch.object(bridge, "quiet", return_value="inactive\n"), \
                patch.object(bridge, "dbus") as script, \
                patch.object(bridge.subprocess, "run") as restart:
            with self.assertRaises(bridge.NotifierSwitchError):
                bridge.switch_notifier("shell")
            script.assert_not_called()
            restart.assert_not_called()

    def test_malformed_widget_handoff_response_never_restarts_plasma(self):
        for reply in (None, "", "[]", "null", "false", "{}", '{"status":"unknown"}'):
            with self.subTest(reply=reply), patch.object(bridge, "notifier", return_value="plasma"), \
                    patch.object(bridge, "quiet", return_value="active\n"), \
                    patch.object(bridge, "dbus", return_value=reply), \
                    patch.object(bridge.subprocess, "run") as restart:
                with self.assertRaises(bridge.NotifierSwitchError):
                    bridge.switch_notifier("shell")
                restart.assert_not_called()

    def test_managed_widget_handoff_restarts_plasma(self):
        with patch.object(bridge, "notifier", return_value="plasma"), \
                patch.object(bridge, "quiet", return_value="active\n"), \
                patch.object(bridge, "dbus", return_value='{"status":"ready","removed":1}') as script, \
                patch.object(bridge.subprocess, "run") as restart:
            bridge.switch_notifier("shell")
            self.assertEqual(script.call_args.args[-1], bridge.DROP_PLASMA_WIDGETS)
            restart.assert_called_once_with(
                ["systemctl", "--user", "restart", "plasma-plasmashell.service"],
                capture_output=True, timeout=30, check=True)


if __name__ == "__main__":
    unittest.main()
