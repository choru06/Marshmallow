#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise the nearby Wi-Fi policy without a real radio or credentials."""
import importlib.util
from pathlib import Path
import subprocess
import unittest
from unittest.mock import Mock

PATH = Path(__file__).resolve().parents[1] / "companion-shell/wifi_nearby.py"
spec = importlib.util.spec_from_file_location("wifi_nearby", PATH)
wifi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wifi)

A = "00:11:22:33:44:55"
B = "00:11:22:33:44:66"
C = "00:11:22:33:44:77"


def row(address=A, name="Cafe", signal=75, security="--", active=False):
    escape = lambda value: str(value).replace("\\", "\\\\").replace(":", "\\:")
    return ":".join(escape(value) for value in ("*" if active else "", name, address, signal, security))


class NearbyWifiTests(unittest.TestCase):
    def test_decodes_names_and_addresses_and_orders_connected_first(self):
        raw = "\n".join((row(A, "집:5G\\mesh", 89, "WPA2"), row(B, "Cafe", 10, active=True),
                         row(C, "Guest", 80, "OWE")))
        self.assertEqual(wifi.parse_scan(raw), [
            {"name": "Cafe", "bssid": B, "signal": 10, "open": True, "active": True},
            {"name": "집:5G\\mesh", "bssid": A, "signal": 89, "open": False, "active": False},
            {"name": "Guest", "bssid": C, "signal": 80, "open": False, "active": False}])

    def test_bad_hidden_and_conflicting_rows_are_not_selectable(self):
        raw = "\n".join((row(A), row(A, security="WPA2"), row(B, name=""), row(C, signal=101),
                         row("--help"), row(C, name="bad\x1bname"), "broken\\q:1", row(B, name="ok")))
        self.assertEqual([item["bssid"] for item in wifi.parse_scan(raw)], [B])

    def test_duplicate_access_point_keeps_active_and_strongest_reading(self):
        rows = wifi.parse_scan("\n".join((row(A, signal=40), row(A, signal=60), row(A, signal=30, active=True))))
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["active"])
        self.assertEqual(rows[0]["signal"], 60)

    def test_scan_only_when_requested_and_bounded(self):
        raw = "\n".join(row(f"00:11:22:33:44:{i:02X}", name=f"AP {i}") for i in range(60))
        run = Mock(return_value=raw)
        self.assertEqual(len(wifi.scan(run)), 40)
        run.assert_called_once_with(wifi.scan_command(True), timeout=12)
        self.assertEqual(wifi.scan_command(True)[-2:], ["--rescan", "yes"])

    def test_scan_failure_is_not_empty_success(self):
        run = Mock(side_effect=subprocess.CalledProcessError(1, "nmcli"))
        with self.assertRaises(wifi.WifiError) as caught:
            wifi.scan(run)
        self.assertEqual(caught.exception.code, "wifi-scan-failed")

    def test_join_only_the_selected_open_bssid_and_verify_active(self):
        run = Mock(side_effect=["enabled:enabled", row(A), "", row(A, active=True)])
        wifi.join_open(run, A.lower(), "Cafe")
        self.assertEqual([call.args[0] for call in run.call_args_list], [
            ["nmcli", "-t", "-f", "WIFI-HW,WIFI", "radio"], wifi.scan_command(False),
            ["nmcli", "device", "wifi", "connect", A], wifi.scan_command(False)])

    def test_refuses_invalid_address_without_any_command(self):
        for invalid in ("--help", "Cafe", "00:11:22:33:44:55\n", "00:11:22:33:44:5G"):
            with self.subTest(invalid=invalid):
                run = Mock()
                with self.assertRaises(wifi.WifiError):
                    wifi.join_open(run, invalid, "Cafe")
                run.assert_not_called()

    def test_refuses_disabled_radio(self):
        run = Mock(return_value="enabled:disabled")
        with self.assertRaises(wifi.WifiError):
            wifi.join_open(run, A, "Cafe")
        self.assertEqual(run.call_count, 1)

    def test_refuses_disappeared_or_secured_network(self):
        for raw in (row(B), row(A, name="Renamed"), row(A, security="WPA2"), row(A, security="OWE"), row(A, security="?")):
            with self.subTest(raw=raw):
                run = Mock(side_effect=["enabled:enabled", raw])
                with self.assertRaises(wifi.WifiError):
                    wifi.join_open(run, A, "Cafe")
                self.assertEqual(run.call_count, 2)

    def test_already_connected_does_not_write(self):
        run = Mock(side_effect=["enabled:enabled", row(A, active=True)])
        wifi.join_open(run, A, "Cafe")
        self.assertEqual(run.call_count, 2)

    def test_wrong_active_bssid_or_failed_read_is_not_success(self):
        for after in (row(B, active=True), subprocess.CalledProcessError(1, "nmcli")):
            with self.subTest(after=after):
                run = Mock(side_effect=["enabled:enabled", row(A), "", after])
                with self.assertRaises(wifi.WifiError) as caught:
                    wifi.join_open(run, A, "Cafe")
                self.assertEqual(caught.exception.code, "wifi-open-unconfirmed")
                self.assertEqual(run.call_count, 4)

    def test_write_failure_is_not_replayed(self):
        run = Mock(side_effect=["enabled:enabled", row(A), subprocess.TimeoutExpired("nmcli", 15)])
        with self.assertRaises(wifi.WifiError) as caught:
            wifi.join_open(run, A, "Cafe")
        self.assertEqual(caught.exception.code, "wifi-open-failed")
        self.assertEqual(run.call_count, 3)


if __name__ == "__main__":
    unittest.main()
