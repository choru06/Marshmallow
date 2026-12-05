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


def parse_scan(raw):
    rows, conflicts = {}, set()
    for line in raw.split("\n"):
        values = fields(line)
        if not values or len(values) != 5:
            continue
        active, name, address, signal, security = values
        if (active not in ("", "*") or not valid_name(name) or not MAC.fullmatch(address)
                or not re.fullmatch(r"[0-9]{1,3}", signal) or int(signal) > 100):
            continue
        address = address.upper()
        item = {"name": name, "bssid": address, "signal": int(signal),
                "open": security in ("", "--"), "active": active == "*"}
        previous = rows.get(address)
        if previous:
            if previous["name"] != name or previous["open"] != item["open"]:
                conflicts.add(address)
                continue
            item["signal"] = max(item["signal"], previous["signal"])
            item["active"] = item["active"] or previous["active"]
        rows[address] = item
    return sorted((item for address, item in rows.items() if address not in conflicts),
                  key=lambda item: (not item["active"], -item["signal"], item["name"].casefold(), item["bssid"]))


def scan_command(rescan):
    return ["nmcli", "-t", "-e", "yes", "-f", "IN-USE,SSID,BSSID,SIGNAL,SECURITY",
            "device", "wifi", "list", "--rescan", "yes" if rescan else "no"]


def scan(run):
    try:
        rows = parse_scan(run(scan_command(True), timeout=12))
    except (OSError, subprocess.SubprocessError) as error:
        raise WifiError("wifi-scan-failed", "주변 Wi-Fi를 찾지 못했습니다. Wi-Fi를 확인하고 다시 시도하세요.") from error
    # One visible row per name/security class; keep the connected/strongest AP.
    unique = {}
    for item in rows:
        unique.setdefault((item["name"], item["open"]), item)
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
        run(["nmcli", "device", "wifi", "connect", address], timeout=15)
    except (OSError, subprocess.SubprocessError) as error:
        raise WifiError("wifi-open-failed", "Wi-Fi에 연결하지 못했습니다. 다시 검색하고 시도하세요.") from error
    try:
        after = parse_scan(run(scan_command(False), timeout=3))
    except (OSError, subprocess.SubprocessError):
        after = []
    if not any(item["bssid"] == address and item["name"] == name and item["open"] and item["active"] for item in after):
        raise WifiError("wifi-open-unconfirmed", "Wi-Fi 연결을 확인하지 못했습니다. 다시 검색하세요.")
