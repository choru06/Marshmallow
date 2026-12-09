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


def profiles(*items):
    escape = lambda name: name.replace("\\", "\\\\").replace(":", "\\:")
    return "\n".join(f"{profile_id}:802-11-wireless:{escape(name)}" for profile_id, name in items)


class NearbyWifiTests(unittest.TestCase):
    def test_chunk_parser_matches_character_reference(self):
        from itertools import product

        def reference(line):
            result, part, escaped = [], [], False
            for char in line:
                if escaped:
                    if char not in '\\:':
                        return None
                    part.append(char)
                    escaped = False
                elif char == '\\':
                    escaped = True
                elif char == ':':
                    result.append(''.join(part))
                    part = []
                else:
                    part.append(char)
            return None if escaped else result + [''.join(part)]

        for length in range(7):
            for chars in product('a:\\\n한', repeat=length):
                line = ''.join(chars)
                self.assertEqual(wifi.fields(line), reference(line), repr(line))

    def test_name_control_policy_and_bounds(self):
        for code in (*range(160), *range(0x2028, 0x2030), *range(0x2065, 0x206b),
                     0xd800, 0x1f600):
            char = chr(code)
            rejected = code < 32 or 127 <= code <= 159 or 0x202a <= code <= 0x202e or 0x2066 <= code <= 0x2069
            self.assertEqual(wifi.valid_name('a' + char), not rejected, hex(code))
        self.assertFalse(wifi.valid_name(''))
        self.assertTrue(wifi.valid_name('한' * 256))
        self.assertFalse(wifi.valid_name('한' * 257))
        self.assertFalse(wifi.valid_name(None))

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

    def test_create_autoconnect_off_and_activate_exact_uuid(self):
        run = Mock(side_effect=["enabled:enabled", row(), profiles((SAVED, "Office")),
                                "", "no\n", "", row(active=True),
                                profiles((NEW, "Cafe"), (SAVED, "Office"))])
        with patch("uuid.uuid4", return_value=NEW):
            wifi.join_open(run, A.lower(), "Cafe")
        self.assertEqual([call.args[0] for call in run.call_args_list], [
            ["nmcli", "-t", "-f", "WIFI-HW,WIFI", "radio"], wifi.scan_command(False), wifi.PROFILES,
            ["nmcli", "connection", "add", "save", "yes", "type", "wifi", "ifname", "*",
             "con-name", "Cafe", "ssid", "Cafe", "connection.uuid", NEW, "connection.autoconnect", "no"],
            ["nmcli", "-g", "connection.autoconnect", "connection", "show", "uuid", NEW],
            ["nmcli", "connection", "up", "uuid", NEW, "ap", A], wifi.scan_command(False),
            wifi.PROFILES + ["--active"]])

    def test_external_profile_created_during_activation_is_untouched(self):
        concurrent = "f0000000-1111-4222-8333-444455556666"
        saved = {SAVED: ("Office", True)}
        modified = []
        connected = False

        def run(args, *, timeout):
            nonlocal connected
            if args[-1] == "radio":
                return "enabled:enabled"
            if args == wifi.scan_command(False):
                return row(active=connected)
            if args[1:3] == ["connection", "add"]:
                profile_id = args[args.index("connection.uuid") + 1]
                name = args[args.index("ssid") + 1]
                auto = args[args.index("connection.autoconnect") + 1] == "yes"
                saved[profile_id] = (name, auto)
                return ""
            if args[1:3] == ["connection", "up"]:
                self.assertEqual(args, ["nmcli", "connection", "up", "uuid", NEW, "ap", A])
                connected = True
                saved[concurrent] = ("Other app", True)
                return ""
            if args[1:3] == ["connection", "modify"]:
                profile_id = args[4]
                modified.append(profile_id)
                saved[profile_id] = (saved[profile_id][0], False)
                return ""
            if args[1:3] == ["-g", "connection.autoconnect"]:
                return "yes\n" if saved[args[-1]][1] else "no\n"
            if "UUID,TYPE,NAME" in args:
                selected = {NEW: saved[NEW]} if "--active" in args else saved
                return profiles(*[(key, value[0]) for key, value in selected.items()])
            self.fail("Unexpected command: " + repr(args))

        with patch("uuid.uuid4", return_value=NEW):
            wifi.join_open(run, A, "Cafe")
        self.assertEqual(saved[concurrent], ("Other app", True))
        self.assertEqual(saved[SAVED], ("Office", True))
        self.assertEqual(saved[NEW], ("Cafe", False))
        self.assertEqual(modified, [])

    def test_existing_same_name_refuses_new_profile(self):
        run = Mock(side_effect=["enabled:enabled", row(), profiles((SAVED, "Cafe"))])
        with self.assertRaises(wifi.WifiError) as caught:
            wifi.join_open(run, A, "Cafe")
        self.assertEqual(caught.exception.code, "wifi-open-saved")
        self.assertEqual(run.call_count, 3)

    def test_profile_list_failure_refuses_before_connecting(self):
        for failure in (subprocess.CalledProcessError(1, "nmcli"), subprocess.TimeoutExpired("nmcli", 3),
                        "malformed", profiles((SAVED, "Office"), (SAVED, "Other"))):
            with self.subTest(failure=failure):
                run = Mock(side_effect=["enabled:enabled", row(), failure])
                with self.assertRaises(wifi.WifiError) as caught:
                    wifi.join_open(run, A, "Cafe")
                self.assertEqual(caught.exception.code, "wifi-open-unavailable")
                self.assertEqual(run.call_count, 3)

    def test_ambiguous_add_never_activates_or_modifies_other_profiles(self):
        run = Mock(side_effect=["enabled:enabled", row(), profiles((SAVED, "Office")),
                                subprocess.TimeoutExpired("nmcli", 5)])
        with patch("uuid.uuid4", return_value=NEW), self.assertRaises(wifi.WifiError) as caught:
            wifi.join_open(run, A, "Cafe")
        self.assertEqual(caught.exception.code, "wifi-open-profile-unconfirmed")
        self.assertEqual(run.call_count, 4)

    def test_missing_autoconnect_confirmation_refuses_activation(self):
        for state in ("yes\n", "", subprocess.TimeoutExpired("nmcli", 3)):
            with self.subTest(state=state):
                run = Mock(side_effect=["enabled:enabled", row(), "", "", state])
                with patch("uuid.uuid4", return_value=NEW), self.assertRaises(wifi.WifiError) as caught:
                    wifi.join_open(run, A, "Cafe")
                self.assertEqual(caught.exception.code, "wifi-open-profile-unconfirmed")
                self.assertEqual(run.call_count, 5)

    def test_activation_failure_retains_only_manual_profile_and_never_retries(self):
        run = Mock(side_effect=["enabled:enabled", row(), "", "", "no\n",
                                subprocess.TimeoutExpired("nmcli", 15)])
        with patch("uuid.uuid4", return_value=NEW), self.assertRaises(wifi.WifiError) as caught:
            wifi.join_open(run, A, "Cafe")
        self.assertEqual(caught.exception.code, "wifi-open-failed")
        self.assertEqual(run.call_count, 6)

    def test_active_bssid_and_exact_uuid_both_required(self):
        for ap, active in ((row(B, active=True), profiles((NEW, "Cafe"))),
                           (row(active=True), profiles((SAVED, "Cafe"))),
                           (row(active=True), subprocess.TimeoutExpired("nmcli", 3))):
            with self.subTest(ap=ap, active=active):
                run = Mock(side_effect=["enabled:enabled", row(), "", "", "no\n", "", ap, active])
                with patch("uuid.uuid4", return_value=NEW), self.assertRaises(wifi.WifiError) as caught:
                    wifi.join_open(run, A, "Cafe")
                self.assertEqual(caught.exception.code, "wifi-open-unconfirmed")
                self.assertEqual(run.call_count, 8)

    def test_profile_listing_rejects_ambiguity_and_decodes_literal_names(self):
        raw = profiles((SAVED, "집:5G\\mesh")) + "\n11111111-2222-3333-4444-555555555555:802-3-ethernet:Wired"
        self.assertEqual(wifi.wifi_profiles(Mock(return_value=raw)), {SAVED: "집:5G\\mesh"})
        for raw in ("malformed", profiles((SAVED, "A"), (SAVED, "B")), "not-a-uuid:802-11-wireless:Cafe"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                wifi.wifi_profiles(Mock(return_value=raw))

    def test_invalid_utf8_or_oversized_ssid_does_not_write(self):
        for name in ("😀" * 9, "\ud800", "x" * 33):
            run = Mock()
            with self.assertRaises(wifi.WifiError) as caught:
                wifi.join_open(run, A, name)
            self.assertEqual(caught.exception.code, "wifi-open-invalid")
            run.assert_not_called()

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

    def test_bridge_refreshes_state_after_ambiguous_profile_or_activation_result(self):
        state = {"enabled": True, "name": "Cafe", "state": "connected"}
        selection = '{"bssid": "%s", "name": "Cafe"}' % A
        changed = {"wifiList": [], "wifi": state}
        for code, value in (("wifi-open-autoconnect", changed), ("wifi-open-profile-unconfirmed", changed),
                            ("wifi-open-failed", changed), ("wifi-open-unconfirmed", changed),
                            ("wifi-open-saved", changed), ("wifi-open-unavailable", None)):
            with self.subTest(code=code), \
                 patch.object(wifi, "join_open", side_effect=wifi.WifiError(code, "메시지")), \
                 patch.object(bridge, "wifi", return_value=state), patch.object(bridge, "wifi_list", return_value=[]):
                with self.assertRaises(bridge.BridgeError) as caught:
                    bridge.main(["wifi-join-open", selection])
                self.assertEqual((caught.exception.code, caught.exception.message, caught.exception.value),
                                 (code, "메시지", value))


class SavedWifiIdentityTests(unittest.TestCase):
    target = '11111111-1111-4111-8111-111111111111'
    other = '22222222-2222-4222-8222-222222222222'

    @staticmethod
    def row(uuid, name='Home', kind='802-11-wireless'):
        return f'{uuid}:{kind}:{name.replace(chr(92), chr(92)*2).replace(":", chr(92)+":")}\n'

    def test_ambiguous_missing_or_malformed_observation_never_activates(self):
        for listing in ('', 'malformed', self.row(self.other, 'Other'),
                        self.row(self.target) + self.row(self.other),
                        self.row(self.target) + self.row(self.target, kind='802-3-ethernet'),
                        self.row(self.target, kind='802-3-ethernet') + self.row(self.target),
                        self.row(self.target) + self.row(self.target.upper()),
                        subprocess.TimeoutExpired('nmcli', 3)):
            with self.subTest(listing=listing), patch.object(bridge, 'output', side_effect=[listing]) as command, \
                    patch.object(bridge, 'wifi_snapshot') as refresh:
                with self.assertRaises(bridge.BridgeError) as caught:
                    bridge.connect_wifi('Home')
                self.assertEqual(caught.exception.code, 'wifi-connect-failed')
                command.assert_called_once_with(wifi.PROFILES, timeout=3)
                refresh.assert_not_called()

    def test_literal_name_is_resolved_once_then_only_uuid_is_activated(self):
        name = '--ask:집\\mesh'
        radio = {'enabled': True, 'name': 'Other', 'state': 'connected'}
        rows = [{'name': name, 'active': True, 'disconnectId': self.target + '@7'}]
        with patch.object(bridge, 'output', side_effect=[self.row(self.target, name), '']) as command, \
                patch.object(bridge, 'wifi_snapshot', return_value=(radio, rows)):
            self.assertEqual(bridge.connect_wifi(name), {'wifi': radio, 'wifiList': rows})
        self.assertEqual(command.call_count, 2)
        self.assertEqual(command.call_args_list[0].args, (wifi.PROFILES,))
        self.assertEqual(command.call_args_list[1].args, (['nmcli', 'connection', 'up', 'uuid', self.target],))
        self.assertEqual(command.call_args_list[1].kwargs, {'timeout': 20})

    def test_matching_name_without_exact_active_uuid_is_not_success(self):
        radio = {'enabled': True, 'name': 'Home', 'state': 'connected'}
        for rows in ([], [{'name': 'Home', 'active': True}],
                     [{'name': 'Home', 'active': True, 'disconnectId': self.other + '@7'}],
                     [{'name': 'Home', 'active': True, 'disconnectId': self.target + '@0'}],
                     [{'name': 'Home', 'active': False, 'disconnectId': self.target + '@7'}],
                     [{'name': 'Other', 'active': True, 'disconnectId': self.target + '@7'}]):
            with self.subTest(rows=rows), patch.object(bridge, 'output', side_effect=[self.row(self.target), '']) as command, \
                    patch.object(bridge, 'wifi_snapshot', return_value=(radio, rows)):
                with self.assertRaises(bridge.BridgeError) as caught:
                    bridge.connect_wifi('Home')
                self.assertEqual(caught.exception.code, 'wifi-connect-failed')
                self.assertEqual(caught.exception.value, {'wifi': radio, 'wifiList': rows})
                self.assertEqual(command.call_count, 2)

    def test_profile_parser_rejects_cross_type_uuid_aliases(self):
        for listing in (self.row(self.target) + self.row(self.target, kind='vpn'),
                        self.row(self.target, kind='vpn') + self.row(self.target)):
            with self.subTest(listing=listing), self.assertRaises(ValueError):
                wifi.wifi_profiles(lambda *a, **k: listing)
        self.assertEqual(wifi.wifi_profiles(lambda *a, **k: self.row(self.other, kind='vpn') + self.row(self.target)),
                         {self.target: 'Home'})

    def test_shared_active_path_never_grants_identity(self):
        path = bridge.WIFI_ACTIVE_PREFIX
        for kind in ('802-11-wireless', '802-3-ethernet'):
            with self.subTest(kind=kind):
                listing = (f'Home:802-11-wireless:yes:{self.target}:{path}7\n'
                           f'Other:{kind}:yes:{self.other}:{path}7\n'
                           f'Valid:802-11-wireless:yes:{self.other}:{path}8\n')
                with patch.object(bridge, 'quiet', return_value=listing), \
                        patch.object(bridge, 'wifi_visible_signals', return_value=''):
                    rows = {row['name']: row for row in bridge.wifi_list()}
                self.assertNotIn('disconnectId', rows['Home'])
                if kind == '802-11-wireless':
                    self.assertNotIn('disconnectId', rows['Other'])
                self.assertEqual(rows['Valid']['disconnectId'], self.other + '@8')


if __name__ == "__main__":
    unittest.main()
