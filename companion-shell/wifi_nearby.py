# SPDX-License-Identifier: MIT
"""Bounded, explicit NetworkManager scan and open-network activation."""
import re
import subprocess
import uuid

MAC = re.compile(r"(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}")


class WifiError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


UNSAFE_NAME = re.compile(r'[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]')
FIELD_TOKEN = re.compile(r'\\[\\:]|\\|:')


def valid_name(name):
    return isinstance(name, str) and 0 < len(name) <= 256 and UNSAFE_NAME.search(name) is None


def fields(line):
    """nmcli terse mode escapes both colons and backslashes."""
    # Profile rows often have no escapes; split them entirely in C. For
    # escaped rows, walk only delimiters/escapes, not every Unicode character.
    if '\\' not in line:
        return line.split(':')
    result, part, start = [], [], 0
    for match in FIELD_TOKEN.finditer(line):
        token = match[0]
        if token == '\\':
            return None
        part.append(line[start:match.start()])
        start = match.end()
        if token == ':':
            result.append(''.join(part))
            part.clear()
        else:
            part.append(token[1])
    part.append(line[start:])
    result.append(''.join(part))
    return result


def security_kind(security):
    """nmcli's SECURITY column as what the shell can offer for it.

    "personal" (WPA/WPA2/WPA3 with a passphrase) can be joined with a password
    in the standalone session; "enterprise" (802.1X) and "other" (WEP, OWE, …)
    cannot, and the shell says so instead of offering a password field.
    """
    if security in ("", "--"):
        return "open"
    tokens = security.split()
    if "802.1X" in tokens:
        return "enterprise"
    if tokens and all(token in ("WPA1", "WPA2", "WPA3") for token in tokens):
        return "personal"
    return "other"


def frequency_band(value):
    # nmcli's C-locale FREQ is expressed in MHz. Unknown and malformed
    # frequencies are not evidence of a band; never guess from the SSID.
    match = re.fullmatch(r"([0-9]{4}) MHz", value)
    if not match:
        return None
    mhz = int(match[1])
    if 2400 <= mhz <= 2500:
        return "2.4"
    if 4900 <= mhz < 5925:
        return "5"
    if 5925 <= mhz <= 7125:
        return "6"
    return None


def parse_scan(raw):
    rows, conflicts, band_conflicts = {}, set(), set()
    for line in raw.split("\n"):
        values = fields(line)
        if not values or len(values) not in (5, 6):
            continue
        active, name, address, signal, security = values[:5]
        band = frequency_band(values[5]) if len(values) == 6 else None
        if (active not in ("", "*") or not valid_name(name) or not MAC.fullmatch(address)
                or not re.fullmatch(r"[0-9]{1,3}", signal) or int(signal) > 100):
            continue
        address = address.upper()
        kind = security_kind(security)
        item = {"name": name, "bssid": address, "signal": int(signal),
                "open": kind == "open", "security": kind, "active": active == "*"}
        previous = rows.get(address)
        if previous:
            if previous["name"] != name or previous["security"] != item["security"]:
                conflicts.add(address)
                continue
            item["signal"] = max(item["signal"], previous["signal"])
            item["active"] = item["active"] or previous["active"]
            old_band = previous.get("band")
            if old_band and band and old_band != band:
                band_conflicts.add(address)
            band = band or old_band
        if band and address not in band_conflicts:
            item["band"] = band
        rows[address] = item
    return sorted((item for address, item in rows.items() if address not in conflicts),
                  key=lambda item: (not item["active"], -item["signal"], item["name"].casefold(), item["bssid"]))


def scan_command(rescan):
    columns = "IN-USE,SSID,BSSID,SIGNAL,SECURITY" + (",FREQ" if rescan else "")
    return ["nmcli", "-t", "-e", "yes", "-f", columns,
            "device", "wifi", "list", "--rescan", "yes" if rescan else "no"]


def scan(run):
    try:
        rows = parse_scan(run(scan_command(True), timeout=12))
    except (OSError, subprocess.SubprocessError) as error:
        raise WifiError("wifi-scan-failed", "주변 Wi-Fi를 찾지 못했습니다. Wi-Fi를 확인하고 다시 시도하세요.") from error
    # One visible row per name/security class; keep the connected/strongest AP.
    unique = {}
    for item in rows:
        unique.setdefault((item["name"], item["security"]), item)
    return list(unique.values())[:40]


def join_open(run, address, name):
    try:
        ssid_valid = valid_name(name) and len(name.encode("utf-8")) <= 32
    except UnicodeError:
        ssid_valid = False
    if not isinstance(address, str) or not MAC.fullmatch(address) or not ssid_valid:
        raise WifiError("wifi-open-invalid", "선택한 Wi-Fi를 확인하고 다시 검색하세요.")
    address = address.upper()
    try:
        radio = run(["nmcli", "-t", "-f", "WIFI-HW,WIFI", "radio"], timeout=3).strip()
        if radio != "enabled:enabled":
            raise WifiError("wifi-open-disabled", "Wi-Fi가 꺼져 있습니다. Wi-Fi를 켜고 다시 시도하세요.")
        before = parse_scan(run(scan_command(False), timeout=3))
    except (OSError, subprocess.SubprocessError) as error:
        raise WifiError("wifi-open-unavailable", "Wi-Fi 상태를 확인하지 못했습니다. 다시 검색하세요.") from error
    chosen = next((item for item in before if item["bssid"] == address and item["name"] == name), None)
    if not chosen or not chosen["open"]:
        raise WifiError("wifi-open-changed", "선택한 Wi-Fi가 바뀌었습니다. 다시 검색하세요.")
    if chosen["active"]:
        return
    try:
        known = wifi_profiles(run)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise WifiError("wifi-open-unavailable", "Wi-Fi 상태를 확인하지 못했습니다. 다시 검색하세요.") from error
    if name in known.values():
        raise WifiError("wifi-open-saved", "같은 이름의 저장된 Wi-Fi가 있습니다. 저장된 네트워크에서 직접 선택하세요.")
    profile_id = str(uuid.uuid4())
    if profile_id in known:
        raise WifiError("wifi-open-unavailable", "Wi-Fi 프로필을 확인하지 못했습니다. 다시 시도하세요.")
    # Create exactly one owned, manual profile before activation. Never infer
    # ownership from a before/after difference: another client may save a
    # completely unrelated profile while our request is in flight.
    try:
        run(["nmcli", "connection", "add", "save", "yes", "type", "wifi", "ifname", "*",
             "con-name", name, "ssid", name, "connection.uuid", profile_id,
             "connection.autoconnect", "no"], timeout=5)
        auto = run(["nmcli", "-g", "connection.autoconnect", "connection", "show", "uuid", profile_id], timeout=3)
        if auto.strip() != "no":
            raise ValueError("manual profile not confirmed")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        # A timed-out add may have committed. Do not replay or delete a
        # profile of uncertain state; the requested settings are manual-only.
        raise WifiError("wifi-open-profile-unconfirmed", "수동 연결 프로필을 확인하지 못했습니다. 저장된 네트워크를 확인하세요.") from error
    try:
        run(["nmcli", "connection", "up", "uuid", profile_id, "ap", address], timeout=15)
    except (OSError, subprocess.SubprocessError) as error:
        # A timed-out activation may still complete. Keep the manual profile
        # available for a deliberate retry through the saved network list.
        raise WifiError("wifi-open-failed", "Wi-Fi에 연결하지 못했습니다. 저장된 네트워크에서 다시 시도하세요.") from error
    try:
        after = parse_scan(run(scan_command(False), timeout=3))
        active = wifi_profiles(run, active=True)
    except (OSError, ValueError, subprocess.SubprocessError):
        after, active = [], {}
    if active.get(profile_id) != name or not any(item["bssid"] == address and item["name"] == name
            and item["open"] and item["active"] for item in after):
        raise WifiError("wifi-open-unconfirmed", "Wi-Fi 연결을 확인하지 못했습니다. 저장된 네트워크를 확인하세요.")


PROFILES = ["nmcli", "-t", "-e", "yes", "-f", "UUID,TYPE,NAME", "connection", "show"]
PROFILE_UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")


def wifi_profiles(run, *, active=False):
    """Exact observed Wi-Fi UUID/name pairs; ambiguity is not an empty list."""
    rows, other_ids = {}, set()
    for line in run(PROFILES + (["--active"] if active else []), timeout=3).split("\n"):
        if not line:
            continue
        values = fields(line)
        if not values or len(values) != 3 or not PROFILE_UUID.fullmatch(values[0]) or not values[1]:
            raise ValueError("invalid connection profile")
        profile_id, kind, name = values
        profile_id = profile_id.lower()
        if kind != "802-11-wireless":
            if profile_id in rows:
                raise ValueError("ambiguous Wi-Fi profile")
            other_ids.add(profile_id)
            continue
        if not name or profile_id in rows or profile_id in other_ids:
            raise ValueError("ambiguous Wi-Fi profile")
        rows[profile_id] = name
    return rows
