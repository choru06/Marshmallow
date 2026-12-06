# SPDX-License-Identifier: MIT
"""Bounded, explicit NetworkManager scan and open-network activation."""
import re
import subprocess

MAC = re.compile(r"(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}")


class WifiError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def valid_name(name):
    return isinstance(name, str) and 0 < len(name) <= 256 and not any(
        ord(char) < 32 or 127 <= ord(char) <= 159 or char in "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
        for char in name)


def fields(line):
    """nmcli terse mode escapes both colons and backslashes."""
    result, part, escaped = [], [], False
    for char in line:
        if escaped:
            if char not in "\\:":
                return None
            part.append(char)
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == ":":
            result.append("".join(part))
            part = []
        else:
            part.append(char)
    return None if escaped else result + ["".join(part)]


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
    if not isinstance(address, str) or not MAC.fullmatch(address) or not valid_name(name):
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
        # Without a list of existing profiles a new one could not be told apart
        # afterwards, so its autoconnect could not be switched off: do not join.
        known = wifi_profiles(run)
    except (OSError, subprocess.SubprocessError) as error:
        raise WifiError("wifi-open-unavailable", "Wi-Fi 상태를 확인하지 못했습니다. 다시 검색하세요.") from error
    try:
        run(["nmcli", "device", "wifi", "connect", address], timeout=15)
        joined = True
    except (OSError, subprocess.SubprocessError):
        joined = False
    # `device wifi connect` has no autoconnect option: the profile it creates
    # would rejoin this name on its own later. Turn that off on every Wi-Fi
    # profile that did not exist before, also after a failed or timed-out
    # attempt. A profile the user had already saved keeps its own setting.
    contained = disable_new_autoconnect(run, known)
    if not joined:
        if not contained:
            raise WifiError("wifi-open-autoconnect", "Wi-Fi에 연결하지 못했고 새로 저장된 네트워크의 자동 연결을 끄지 못했습니다. 인터넷 설정에서 확인하세요.")
        raise WifiError("wifi-open-failed", "Wi-Fi에 연결하지 못했습니다. 다시 검색하고 시도하세요.")
    try:
        after = parse_scan(run(scan_command(False), timeout=3))
    except (OSError, subprocess.SubprocessError):
        after = []
    confirmed = any(item["bssid"] == address and item["name"] == name and item["open"] and item["active"] for item in after)
    if not contained:
        raise WifiError("wifi-open-autoconnect", "연결했지만 자동 연결을 끄지 못했습니다. 인터넷 설정에서 이 네트워크의 자동 연결을 꺼 주세요."
                        if confirmed else "Wi-Fi 연결을 확인하지 못했고 자동 연결도 끄지 못했습니다. 인터넷 설정에서 확인하세요.")
    if not confirmed:
        raise WifiError("wifi-open-unconfirmed", "Wi-Fi 연결을 확인하지 못했습니다. 다시 검색하세요.")


PROFILES = ["nmcli", "-t", "-f", "UUID,TYPE", "connection", "show"]
PROFILE = re.compile(r"([0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}):802-11-wireless")


def wifi_profiles(run):
    """UUIDs of every saved or in-memory Wi-Fi profile (UUIDs need no escaping)."""
    return {match[1].lower() for match in map(PROFILE.fullmatch, run(PROFILES, timeout=3).split("\n")) if match}


def disable_new_autoconnect(run, known):
    """Switch autoconnect off on Wi-Fi profiles created since `known`; False if unsure."""
    try:
        pending = sorted(wifi_profiles(run) - known)
    except (OSError, subprocess.SubprocessError):
        return False
    complete = True
    for uuid in pending:
        try:
            run(["nmcli", "connection", "modify", "uuid", uuid, "connection.autoconnect", "no"], timeout=5)
        except (OSError, subprocess.SubprocessError):
            # One failed profile must not prevent cleanup of the others.
            # Never replay an ambiguous write or report partial success.
            complete = False
    return complete
