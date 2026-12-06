#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise the nearby Wi-Fi policy without a real radio or credentials."""
import importlib.util
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

PATH = Path(__file__).resolve().parents[1] / "companion-shell/wifi_nearby.py"
spec = importlib.util.spec_from_file_location("wifi_nearby", PATH)
wifi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wifi)
# bridge.py imports the helper by name for these commands only.
sys.modules["wifi_nearby"] = wifi
bridge_spec = importlib.util.spec_from_file_location("bridge_wifi_nearby", PATH.with_name("bridge.py"))
bridge = importlib.util.module_from_spec(bridge_spec)
bridge_spec.loader.exec_module(bridge)

A = "00:11:22:33:44:55"
B = "00:11:22:33:44:66"
C = "00:11:22:33:44:77"
SAVED = "0f3c1a2b-1111-4222-8333-944455556666"
NEW = "7d9e0c4a-aaaa-4bbb-8ccc-ddddeeeeffff"


def row(address=A, name="Cafe", signal=75, security="--", active=False, frequency=None):
    escape = lambda value: str(value).replace("\\", "\\\\").replace(":", "\\:")
    values = ("*" if active else "", name, address, signal, security)
    return ":".join(escape(value) for value in (values if frequency is None else (*values, frequency)))


def profiles(*uuids):
    return "\n".join(f"{uuid}:802-11-wireless" for uuid in uuids)


class NearbyWifiTests(unittest.TestCase):
    def test_decodes_names_and_addresses_and_orders_connected_first(self):
        raw = "\n".join((row(A, "집:5G\\mesh", 89, "WPA2"), row(B, "Cafe", 10, active=True),
                         row(C, "Guest", 80, "OWE")))
        self.assertEqual(wifi.parse_scan(raw), [
            {"name": "Cafe", "bssid": B, "signal": 10, "open": True, "security": "open", "active": True},
            {"name": "집:5G\\mesh", "bssid": A, "signal": 89, "open": False, "security": "personal", "active": False},
            {"name": "Guest", "bssid": C, "signal": 80, "open": False, "security": "other", "active": False}])

    def test_security_column_names_what_the_shell_can_join(self):
        for value, kind in (("", "open"), ("--", "open"), ("WPA2", "personal"), ("WPA1 WPA2", "personal"),
                            ("WPA3", "personal"), ("WPA2 WPA3", "personal"), ("WPA2 802.1X", "enterprise"),
                            ("WPA3 802.1X", "enterprise"), ("WEP", "other"), ("OWE", "other"), ("WPA4", "other")):
            self.assertEqual(wifi.security_kind(value), kind, value)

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

    def test_scan_keeps_security_classes_separate_for_same_name(self):
        raw = "\n".join((
            row(A, "Campus", 50, "WPA2"),
            row(B, "Campus", 95, "WPA2 802.1X"),
            row(C, "Campus", 70, "OWE"),
            row("00:11:22:33:44:88", "Campus", 10, "--"),
            row("00:11:22:33:44:99", "Campus", 25, "WPA3", active=True),
            row("00:11:22:33:44:AA", "Campus", 98, "WPA2"),
        ))
        rows = wifi.scan(Mock(return_value=raw))
        self.assertEqual([(item["security"], item["bssid"]) for item in rows], [
            ("personal", "00:11:22:33:44:99"), ("enterprise", B),
            ("other", C), ("open", "00:11:22:33:44:88")])
        self.assertTrue(rows[0]["active"])

    def test_frequency_is_observed_not_guessed_from_name_and_conflicts_are_unknown(self):
        rows = wifi.parse_scan("\n".join((
            row(A, "Office 5G", frequency="2412 MHz"),
            row(B, "Office", frequency="5180 MHz"),
            row(C, "Office 2G", frequency="5955 MHz"),
            row("00:11:22:33:44:88", "bad 6G", frequency="invalid"),
            row("00:11:22:33:44:99", "conflict", frequency="2412 MHz"),
            row("00:11:22:33:44:99", "conflict", frequency="5180 MHz"),
            row("00:11:22:33:44:99", "conflict", frequency="5955 MHz"),
        )))
        bands = {item["bssid"]: item.get("band") for item in rows}
        self.assertEqual(bands, {A:"2.4", B:"5", C:"6", "00:11:22:33:44:88":None,
                                 "00:11:22:33:44:99":None})
        self.assertIn("FREQ", wifi.scan_command(True)[5])
        self.assertNotIn("FREQ", wifi.scan_command(False)[5])

    def test_band_metadata_preserves_connected_representative_and_security_groups(self):
        raw = "\n".join((row(A, "Mesh", 30, "WPA2", True, "2412 MHz"),
                          row(B, "Mesh", 95, "WPA2", False, "5180 MHz"),
                          row(C, "Mesh", 90, "--", False, "5955 MHz")))
        rows = wifi.scan(Mock(return_value=raw))
        self.assertEqual([(item["bssid"],item["band"]) for item in rows], [(A,"2.4"),(C,"6")])
        self.assertTrue(rows[0]["active"])

    def test_scan_failure_is_not_empty_success(self):
        run = Mock(side_effect=subprocess.CalledProcessError(1, "nmcli"))
        with self.assertRaises(wifi.WifiError) as caught:
            wifi.scan(run)
        self.assertEqual(caught.exception.code, "wifi-scan-failed")

    def test_join_only_the_selected_open_bssid_and_verify_active(self):
        run = Mock(side_effect=["enabled:enabled", row(A), profiles(SAVED), "", profiles(SAVED, NEW), "", row(A, active=True)])
        wifi.join_open(run, A.lower(), "Cafe")
        self.assertEqual([call.args[0] for call in run.call_args_list], [
            ["nmcli", "-t", "-f", "WIFI-HW,WIFI", "radio"], wifi.scan_command(False), wifi.PROFILES,
            ["nmcli", "device", "wifi", "connect", A], wifi.PROFILES,
            ["nmcli", "connection", "modify", "uuid", NEW, "connection.autoconnect", "no"], wifi.scan_command(False)])

    def test_reused_saved_profile_keeps_its_own_autoconnect(self):
        run = Mock(side_effect=["enabled:enabled", row(A), profiles(SAVED), "", profiles(SAVED), row(A, active=True)])
        wifi.join_open(run, A, "Cafe")
        self.assertFalse(any(call.args[0][1:3] == ["connection", "modify"] for call in run.call_args_list))

    def test_profile_list_failure_refuses_before_connecting(self):
        for failure in (subprocess.CalledProcessError(1, "nmcli"), subprocess.TimeoutExpired("nmcli", 3)):
            with self.subTest(failure=failure):
                run = Mock(side_effect=["enabled:enabled", row(A), failure])
                with self.assertRaises(wifi.WifiError) as caught:
                    wifi.join_open(run, A, "Cafe")
                self.assertEqual(caught.exception.code, "wifi-open-unavailable")
                self.assertEqual(run.call_count, 3)

    def test_failed_connect_still_disables_autoconnect_on_half_created_profile(self):
        run = Mock(side_effect=["enabled:enabled", row(A), profiles(SAVED), subprocess.TimeoutExpired("nmcli", 15),
                                profiles(SAVED, NEW), ""])
        with self.assertRaises(wifi.WifiError) as caught:
            wifi.join_open(run, A, "Cafe")
        self.assertEqual(caught.exception.code, "wifi-open-failed")
        self.assertEqual(run.call_args_list[-1].args[0],
                         ["nmcli", "connection", "modify", "uuid", NEW, "connection.autoconnect", "no"])
        self.assertEqual(run.call_count, 6, "a failed join is not replayed")

    def test_autoconnect_cleanup_continues_after_individual_failure(self):
        later = "f0000000-1111-4222-8333-444455556666"
        for failure in (OSError("unavailable"), subprocess.TimeoutExpired("nmcli", 5),
                        subprocess.CalledProcessError(1, "nmcli")):
            with self.subTest(failure=failure):
                run = Mock(side_effect=[profiles(later, SAVED, NEW), failure, ""])
                self.assertFalse(wifi.disable_new_autoconnect(run, {SAVED}))
                self.assertEqual([call.args[0] for call in run.call_args_list], [
                    wifi.PROFILES,
                    ["nmcli", "connection", "modify", "uuid", NEW, "connection.autoconnect", "no"],
                    ["nmcli", "connection", "modify", "uuid", later, "connection.autoconnect", "no"]])
                self.assertEqual([call.kwargs["timeout"] for call in run.call_args_list], [3, 5, 5])

    def test_autoconnect_cleanup_does_not_write_without_profile_list(self):
        for failure in (OSError("unavailable"), subprocess.TimeoutExpired("nmcli", 3)):
            with self.subTest(failure=failure):
                run = Mock(side_effect=failure)
                self.assertFalse(wifi.disable_new_autoconnect(run, {SAVED}))
                run.assert_called_once_with(wifi.PROFILES, timeout=3)
        run = Mock(return_value=profiles(SAVED))
        self.assertTrue(wifi.disable_new_autoconnect(run, {SAVED}))
        run.assert_called_once_with(wifi.PROFILES, timeout=3)

    def test_successful_cleanup_updates_only_new_profiles(self):
        later = "f0000000-1111-4222-8333-444455556666"
        run = Mock(side_effect=[profiles(later, SAVED, NEW), "", ""])
        self.assertTrue(wifi.disable_new_autoconnect(run, {SAVED}))
        self.assertEqual([call.args[0][4] for call in run.call_args_list[1:]], [NEW, later])

    def test_autoconnect_left_on_is_reported_not_success(self):
        cases = (
            # Joined and confirmed, but the profile could not be changed.
            (["", profiles(SAVED, NEW), subprocess.CalledProcessError(1, "nmcli"), row(A, active=True)], "연결했지만"),
            # Joined, but the profile list could not be read again.
            (["", subprocess.CalledProcessError(1, "nmcli"), row(A, active=True)], "연결했지만"),
            # Neither joined nor contained.
            ([subprocess.CalledProcessError(4, "nmcli"), subprocess.TimeoutExpired("nmcli", 3)], "연결하지 못했고"),
        )
        for steps, phrase in cases:
            with self.subTest(phrase=phrase, steps=len(steps)):
                run = Mock(side_effect=["enabled:enabled", row(A), profiles(SAVED), *steps])
                with self.assertRaises(wifi.WifiError) as caught:
                    wifi.join_open(run, A, "Cafe")
                self.assertEqual(caught.exception.code, "wifi-open-autoconnect")
                self.assertIn(phrase, caught.exception.message)
                self.assertIn("자동 연결", caught.exception.message)

    def test_profile_parser_only_accepts_wifi_uuids(self):
        raw = "\n".join((profiles(SAVED, NEW), "11111111-2222-3333-4444-555555555555:802-3-ethernet",
                         "not-a-uuid:802-11-wireless", "--help:802-11-wireless"))
        self.assertEqual(wifi.wifi_profiles(Mock(return_value=raw)), {SAVED, NEW})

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
                run = Mock(side_effect=["enabled:enabled", row(A), profiles(SAVED), "", profiles(SAVED, NEW), "", after])
                with self.assertRaises(wifi.WifiError) as caught:
                    wifi.join_open(run, A, "Cafe")
                self.assertEqual(caught.exception.code, "wifi-open-unconfirmed")
                self.assertEqual(run.call_count, 7)

    def test_write_failure_is_not_replayed(self):
        run = Mock(side_effect=["enabled:enabled", row(A), profiles(SAVED), subprocess.TimeoutExpired("nmcli", 15),
                                profiles(SAVED)])
        with self.assertRaises(wifi.WifiError) as caught:
            wifi.join_open(run, A, "Cafe")
        self.assertEqual(caught.exception.code, "wifi-open-failed")
        self.assertEqual(run.call_count, 5)

    def test_bridge_reports_joined_network_with_autoconnect_warning(self):
        state = {"enabled": True, "name": "Cafe", "state": "connected"}
        selection = '{"bssid": "%s", "name": "Cafe"}' % A
        for code, value in (("wifi-open-autoconnect", {"wifiList": [], "wifi": state}), ("wifi-open-failed", None)):
            with self.subTest(code=code), \
                 patch.object(wifi, "join_open", side_effect=wifi.WifiError(code, "메시지")), \
                 patch.object(bridge, "wifi", return_value=state), patch.object(bridge, "wifi_list", return_value=[]):
                with self.assertRaises(bridge.BridgeError) as caught:
                    bridge.main(["wifi-join-open", selection])
                self.assertEqual((caught.exception.code, caught.exception.message, caught.exception.value),
                                 (code, "메시지", value))


if __name__ == "__main__":
    unittest.main()
