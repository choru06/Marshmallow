#!/usr/bin/env python3
"""Read KDE session data. All state-changing commands originate from a UI gesture."""
from collections import Counter, deque
from contextlib import ExitStack
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import fcntl
import gettext
import configparser
import importlib.util
import hashlib
import ipaddress
import json
import os
import pwd
from pathlib import Path
import re
import selectors
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.parse


UUID = r"[\da-fA-F]{8}-[\da-fA-F]{4}-[\da-fA-F]{4}-[\da-fA-F]{4}-[\da-fA-F]{12}"
WINDOW_ID = re.compile(rf"0_(?:\{{{UUID}\}}|{UUID})")
MAC_ADDRESS = re.compile(r"(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}")
NMCLI_ESCAPE = re.compile(r"\\([\\:])")
WIFI_PROFILE = re.compile(r"((?:\\[\\:]|[^\\:\r\n])+):802-11-wireless:(yes|no)(?::([^:\r\n]*):([^:\r\n]*))?")
WIFI_ACTIVE_PREFIX = "/org/freedesktop/NetworkManager/ActiveConnection/"
WIFI_ACTIVE_NUMBER = r"[1-9][0-9]{0,19}"
WIFI_DISCONNECT_ID = re.compile(rf"({UUID})@({WIFI_ACTIVE_NUMBER})", re.ASCII)
WORKSPACE_SHORTCUTS = ("Switch to Previous Desktop", "Switch to Next Desktop")
SHORTCUTS = ("Overview", "Grid View", "Edit Tiles") + WORKSPACE_SHORTCUTS
SHELL_DIR = Path(__file__).resolve().parent
SESSION = {"lock": "", "logout": "promptLogout", "reboot": "promptReboot", "shutdown": "promptShutDown"}
SETTINGS_MODULES = ("kcm_kscreen", "kcm_pulseaudio", "kcm_networkmanagement", "kcm_bluetooth",
                    "kcm_keys", "kcm_keyboard", "kcm_mouse", "kcm_touchpad")


class BridgeError(ValueError):
    """A failure the shell can explain: a stable code plus a user-facing message."""
    def __init__(self, code, message, *, value=None):
        super().__init__(message)
        self.code, self.message = code, message
        self.value = value


class WindowClosedError(BridgeError):
    def __init__(self):
        super().__init__("window-closed", "선택한 창이 닫혔습니다. 다른 창을 고르세요.")


COMMAND_OUTPUT_LIMIT = 8 * 1024 * 1024
COMMAND_WAIT_SLICE = 0.25
COMMAND_REAP_TIMEOUT = 0.2


def _command_clock():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def output(args, *, timeout=4):
    # Stable machine labels, but preserve UTF-8 names and the old newline policy.
    deadline = _command_clock() + timeout
    stdout, stderr = bytearray(), bytearray()

    def remaining():
        left = deadline - _command_clock()
        if left <= 0:
            raise subprocess.TimeoutExpired(args, timeout)
        return left

    # Popen.__exit__ waits without a timeout. A killed task can still be
    # stuck in the kernel, so own the pipes and bounded reap explicitly.
    child = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             env={**os.environ, "LC_ALL": "C"}, bufsize=0)
    try:
        with selectors.PollSelector() as selector:
            selector.register(child.stdout, selectors.EVENT_READ, stdout)
            selector.register(child.stderr, selectors.EVENT_READ, stderr)
            while selector.get_map():
                ready = selector.select(min(COMMAND_WAIT_SLICE, remaining()))
                remaining()
                for key, _ in ready:
                    remaining()
                    budget = COMMAND_OUTPUT_LIMIT - len(stdout) - len(stderr)
                    chunk = os.read(key.fd, min(65536, budget + 1))
                    remaining()
                    if not chunk:
                        selector.unregister(key.fileobj)
                        continue
                    if len(chunk) > budget:
                        raise subprocess.SubprocessError("command output limit exceeded")
                    key.data.extend(chunk)
        while True:
            try:
                code = child.wait(timeout=min(COMMAND_WAIT_SLICE, remaining()))
            except subprocess.TimeoutExpired:
                remaining()
                continue
            remaining()
            break
    finally:
        child.stdout.close()
        child.stderr.close()
        if child.poll() is None:
            try:
                child.kill()
                child.wait(timeout=COMMAND_REAP_TIMEOUT)
            except (OSError, subprocess.TimeoutExpired):
                # Do not block the bridge forever on uninterruptible sleep.
                # Popen can reap later; never retry or signal another PID.
                pass
    def decode(data):
        return data.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
    result = decode(stdout)
    if code:
        raise subprocess.CalledProcessError(code, args, result, decode(stderr))
    remaining()
    return result


def dbus(service, path, interface, method, *args):
    reply = output(["busctl", "--user", "--auto-start=no", "--json=short", "call",
                    service, path, interface, method, *args])
    if not reply.strip():
        return None
    envelope = json.loads(reply)
    if not isinstance(envelope, dict) or not isinstance(envelope.get("data"), list):
        raise ValueError("Invalid D-Bus reply")
    return envelope["data"][0] if envelope["data"] else None


def window_app_id(window_id):
    # GTK and Chromium windows can omit the runner's icon even though KWin
    # knows the corresponding desktop file. Use the UUID, never the caption.
    try:
        fields = dbus("org.kde.KWin", "/KWin", "org.kde.KWin", "getWindowInfo",
                      "s", window_id.removeprefix("0_"))
    except (OSError, ValueError, subprocess.SubprocessError):
        return ""
    if not isinstance(fields, dict):
        return ""
    for key in ("desktopFile", "resourceClass", "resourceName"):
        field = fields.get(key, {})
        value = field.get("data") if isinstance(field, dict) else field
        if isinstance(value, str) and value:
            return Path(value).name.removesuffix(".desktop")
    return ""


def window_exists(window_id):
    """One KWin call: getWindowInfo answers with an empty map for a window that is gone."""
    fields = dbus("org.kde.KWin", "/KWin", "org.kde.KWin", "getWindowInfo", "s", window_id.removeprefix("0_"))
    if fields is not None and not isinstance(fields, dict):
        raise ValueError("Invalid window info")
    return bool(fields)


def windows():
    # The runner translates this keyword in the compositor's locale, independently of QML.
    local = gettext.translation("kwin", fallback=True).pgettext("Note this is a KRunner keyword", "window")
    for query in dict.fromkeys([local, "window", "창"]):
        matches = dbus("org.kde.KWin", "/WindowsRunner", "org.kde.krunner1", "Match", "s", query)
        # KWin also returns layer surfaces here. They have neither an app icon nor a caption.
        if not isinstance(matches, list):
            raise ValueError("Invalid window list")
        result, seen = [], set()
        for row in matches:
            # A window can disappear while KWin assembles its result. One
            # incomplete row must not hide the other windows or crash the CLI.
            if (not isinstance(row, (list, tuple)) or len(row) < 3
                    or not all(isinstance(field, str) for field in row[:3])):
                continue
            ident, title, icon = row[:3]
            if not WINDOW_ID.fullmatch(ident) or ident in seen or not (title.strip() or icon.strip()):
                continue
            seen.add(ident)
            result.append({"id": ident, "title": title, "icon": icon})
        if result:
            missing = [row for row in result if not row["icon"]]
            if len(missing) == 1:
                missing[0]["appId"] = window_app_id(missing[0]["id"])
            elif missing:
                # Independent read-only lookups. Bound simultaneous busctl
                # children and associate each reply with its original UUID.
                with ThreadPoolExecutor(max_workers=min(4, len(missing))) as pool:
                    for row, app_id in zip(missing, pool.map(window_app_id, (row["id"] for row in missing))):
                        row["appId"] = app_id
            return sorted(result, key=lambda item: item["title"].casefold())
    return []


def volume(target="@DEFAULT_AUDIO_SINK@"):
    if not shutil.which("wpctl"):
        return None
    try:
        status = output(["wpctl", "get-volume", target])
        amount = re.search(r"Volume:\s*([0-9.]+)", status)
        return {"value": round(float(amount[1]) * 100), "muted": "[MUTED]" in status} if amount else None
    except (OSError, ValueError, OverflowError, subprocess.SubprocessError):
        return None


def microphone():
    sound = volume("@DEFAULT_AUDIO_SOURCE@")
    if sound is None:
        return {"available": False, "muted": False}
    return {"available": True, "muted": sound["muted"], "value": sound["value"]}


def sinks():
    if not shutil.which("wpctl"):
        return {"sinks": [], "defaultSink": None}
    # Only Audio → Sinks contains output nodes. Sources, playback streams
    # and the stored defaults later in the tree must never be selectable.
    devices, default = [], None
    audio = in_sinks = False
    for raw in output(["wpctl", "status"]).splitlines():
        line = raw.lstrip(" \t│├└─")
        if raw == "Audio":
            audio = True
        elif audio and raw and raw == line:
            break
        elif audio and line.endswith(":"):
            in_sinks = line == "Sinks:"
        elif in_sinks:
            row = re.fullmatch(r"(\*\s*)?([0-9]+)\.\s+(.+)", line)
            if not row:
                continue
            device = int(row[2])
            name = re.sub(r"\s+\[vol:[^\]]*\]\s*$", "", row[3]).strip()
            devices.append({"id": device, "name": name})
            if row[1]:
                default = device
    return {"sinks": devices, "defaultSink": default}


def quiet(args):
    try:
        return output(args)
    except (OSError, subprocess.SubprocessError):
        return ""


SYS_BACKLIGHT = Path("/sys/class/backlight")
# PowerDevil's order: firmware (ACPI) before platform before raw GPU interfaces.
BACKLIGHT_TYPES = {"firmware": 0, "platform": 1, "raw": 2}


def backlight_device():
    """The backlight KDE would drive, or None to let brightnessctl pick its default."""
    names = []
    for line in quiet(["brightnessctl", "-l", "-m", "-c", "backlight"]).splitlines():
        fields = line.split(",")
        if len(fields) >= 5 and fields[1] == "backlight" and re.fullmatch(r"[\w.:-]+", fields[0]):
            names.append(fields[0])
    if len(names) < 2:
        return names[0] if names else None

    def rank(name):
        try:
            kind = (SYS_BACKLIGHT / name / "type").read_text(encoding="ascii").strip()
        except (OSError, UnicodeError):
            kind = ""
        return BACKLIGHT_TYPES.get(kind, len(BACKLIGHT_TYPES)), names.index(name)

    return min(names, key=rank)


def device_args(device):
    return ["-d", device] if device else []


def native_backlight():
    """Read Linux backlight metadata without starting brightnessctl."""
    try:
        paths = sorted(SYS_BACKLIGHT.iterdir(), key=lambda path: path.name)
    except OSError:
        return None
    candidates = []
    for path in paths:
        if not re.fullmatch(r"[\w.:-]+", path.name):
            continue
        try:
            kind = (path / "type").read_text(encoding="ascii").strip()
            maximum = int((path / "max_brightness").read_text(encoding="ascii"))
            current = int((path / "brightness").read_text(encoding="ascii"))
            if 0 < maximum <= 2**32 - 1 and 0 <= current <= maximum:
                candidates.append((BACKLIGHT_TYPES.get(kind, 3), path.name, maximum, current))
        except (OSError, ValueError, UnicodeError):
            continue
    return min(candidates) if candidates else None


def native_brightness_value(device):
    return round(100 * device[3] / device[2]) if device else None


def set_native_brightness(level, device):
    _, name, maximum, _ = device
    raw = max(1, min(maximum, round(maximum * level / 100)))
    # No sudo or permission changes. logind resolves the caller's own session,
    # applies its active-seat checks and accepts the kernel backlight name.
    try:
        output(["busctl", "--system", "--auto-start=no", "call",
                "org.freedesktop.login1", "/org/freedesktop/login1/session/self",
                "org.freedesktop.login1.Session", "SetBrightness", "ssu",
                "backlight", name, str(raw)])
    except (OSError, subprocess.SubprocessError) as error:
        raise BridgeError("brightness-unconfirmed", "화면 밝기를 변경하지 못했습니다. 세션 권한을 확인하세요.") from error
    current = native_backlight()
    if not current or current[1:3] != device[1:3] or current[3] != raw:
        raise BridgeError("brightness-unconfirmed", "변경된 화면 밝기를 확인하지 못했습니다.",
                          value={"brightness": native_brightness_value(current)})
    return {"brightness": native_brightness_value(current)}


def brightness():
    if os.environ.get("MARSHMALLOW_STANDALONE") == "1":
        native = native_backlight()
        if native:
            return native_brightness_value(native)
    if not shutil.which("brightnessctl"):
        return None
    return read_brightness(backlight_device())


def read_brightness(device):
    # Machine-readable form: device,class,current,percent%,max. With several backlights
    # (hybrid GPUs) the default device can be one that does nothing.
    fields = quiet(["brightnessctl", *device_args(device), "-m"]).strip().split(",")
    if len(fields) < 5 or fields[1] != "backlight" or not fields[3].endswith("%"):
        return None
    try:
        return max(0, min(100, int(fields[3][:-1])))
    except ValueError:
        return None


# A captive portal still has no usable internet until the user signs in.
WIFI_CONNECTIVITY = {"full": "full", "limited": "limited", "portal": "portal", "none": "none", "unknown": "unknown"}


def network_default_routes(family):
    """Observe main-table defaults, not the policy route selected for a destination."""
    try:
        raw = output(["ip", "-j", f"-{family}", "route", "show", "table", "main", "default"], timeout=2)
        if len(raw) > 262144:
            raise ValueError("route snapshot limit")
        routes = json.loads(raw)
        if not isinstance(routes, list) or len(routes) > 32:
            raise ValueError("invalid routes")
        rows = []
        for route in routes:
            if (not isinstance(route, dict) or route.get("dst") not in ("default", "0.0.0.0/0", "::/0")
                    or route.get("type", "unicast") != "unicast"):
                raise ValueError("unsupported default route")
            metric = route.get("metric")
            if metric is not None and (type(metric) is not int or not 0 <= metric <= 4294967295):
                raise ValueError("invalid metric")
            hops = route.get("nexthops", [route])
            if not isinstance(hops, list) or not hops or len(rows) + len(hops) > 32:
                raise ValueError("route limit")
            for hop in hops:
                if not isinstance(hop, dict) or "via" in hop or "encap" in hop:
                    raise ValueError("unsupported next hop")
                device = hop.get("dev")
                if (not isinstance(device, str) or not 1 <= len(device) <= 128
                        or any(unicodedata.category(c) in ("Cc", "Cf", "Cs") for c in device)):
                    raise ValueError("invalid route device")
                gateway = hop.get("gateway")
                if gateway is None:
                    if "nhid" in hop or "nhid" in route:
                        raise ValueError("unresolved next hop")
                else:
                    if not isinstance(gateway, str) or "%" in gateway or len(gateway) > 45:
                        raise ValueError("invalid gateway")
                    address = ipaddress.ip_address(gateway)
                    if (address.version != family or address.is_unspecified or address.is_multicast
                            or address.is_loopback):
                        raise ValueError("invalid gateway family")
                    gateway = str(address)
                row = {"device": device, "gateway": gateway, "metric": metric}
                if row not in rows:
                    rows.append(row)
        return rows
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return None


def network_dns_servers(path=Path("/etc/resolv.conf")):
    """Read configured nameservers only, including a possible local resolver stub."""
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK), "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                return None
            raw = stream.read(65537)
        if len(raw) > 65536:
            return None
        servers = []
        for line in raw.decode("utf-8").splitlines():
            fields = re.split(r"[#;]", line, maxsplit=1)[0].split()
            if not fields or fields[0] != "nameserver":
                continue
            if len(fields) != 2 or len(fields[1]) > 64:
                return None
            host, separator, zone = fields[1].partition("%")
            address = ipaddress.ip_address(host)
            if separator and (address.version != 6 or not re.fullmatch(r"[A-Za-z0-9_.-]{1,15}", zone)):
                return None
            if address.is_unspecified or address.is_multicast:
                return None
            server = str(address) + (separator + zone if separator else "")
            if server not in servers:
                servers.append(server)
            if len(servers) > 16:
                return None
        return servers
    except (OSError, ValueError):
        return None


def network_routing():
    """Each source can fail without hiding the others or assigned addresses."""
    if not shutil.which("ip"):
        return {"ipv4": None, "ipv6": None, "dns": network_dns_servers()}
    # Independent, read-only observations: one slow route family must not
    # consume the other family's deadline. Keep DNS on the caller thread.
    with ThreadPoolExecutor(max_workers=2) as pool:
        ipv4 = pool.submit(network_default_routes, 4)
        ipv6 = pool.submit(network_default_routes, 6)
        dns = network_dns_servers()
        return {"ipv4": ipv4.result(), "ipv6": ipv6.result(), "dns": dns}


def network_connectivity_state():
    if not shutil.which("nmcli"):
        return "unavailable"
    try:
        state = output(["nmcli", "--wait", "8", "networking", "connectivity", "check"], timeout=9).strip()
        return state if state in ("full", "limited", "portal", "none", "unknown") else "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def network_name_resolution():
    if not shutil.which("getent"):
        return "unavailable"
    try:
        raw = output(["getent", "ahosts", "example.com."], timeout=5)
        if len(raw) > 65536:
            return "unknown"
        for line in raw.splitlines():
            fields = line.split()
            if len(fields) < 2 or fields[1] not in ("STREAM", "DGRAM", "RAW"):
                continue
            try:
                address = ipaddress.ip_address(fields[0])
            except ValueError:
                continue
            if not address.is_unspecified and not address.is_multicast:
                return "resolved"
        return "unknown"
    except subprocess.CalledProcessError as error:
        return "unresolved" if error.returncode == 2 else "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def network_connectivity_check():
    """Explicit user action only; no fixed third-party HTTP probe or result logging."""
    with ThreadPoolExecutor(max_workers=2) as pool:
        connectivity = pool.submit(network_connectivity_state)
        resolution = pool.submit(network_name_resolution)
        return {"connectivity": connectivity.result(), "resolution": resolution.result()}


def network_addresses():
    """Read assigned addresses, not Internet reachability or connection secrets."""
    if not shutil.which("ip"):
        raise BridgeError("network-unavailable", "네트워크 정보를 확인할 도구가 없습니다.")
    try:
        raw = output(["ip", "-j", "address", "show", "up"], timeout=3)
        if len(raw) > 524288:
            raise ValueError("network snapshot limit")
        devices = json.loads(raw)
        if not isinstance(devices, list) or len(devices) > 64:
            raise ValueError("invalid interface list")
        rows, names, count = [], set(), 0
        for device in devices:
            flags = device["flags"]
            if not isinstance(flags, list) or any(not isinstance(flag, str) for flag in flags):
                raise ValueError("invalid interface flags")
            if "LOOPBACK" in flags or "UP" not in flags:
                continue
            name = device["ifname"]
            if (not isinstance(name, str) or not 1 <= len(name) <= 128 or name in names
                    or any(unicodedata.category(c) in ("Cc", "Cf", "Cs") for c in name)):
                raise ValueError("invalid interface name")
            names.add(name)
            entries = device["addr_info"]
            if not isinstance(entries, list) or len(entries) > 32:
                raise ValueError("invalid address list")
            addresses = set()
            for entry in entries:
                family = {"inet": 4, "inet6": 6}.get(entry["family"])
                if family is None or entry["scope"] not in ("global", "link"):
                    continue
                if entry.get("tentative") or entry.get("dadfailed"):
                    continue
                local, prefix = entry["local"], entry["prefixlen"]
                if not isinstance(local, str) or "%" in local or len(local) > 45:
                    raise ValueError("invalid IP address")
                address = ipaddress.ip_address(local)
                if address.version != family or type(prefix) is not int or not 0 <= prefix <= address.max_prefixlen:
                    raise ValueError("invalid IP prefix")
                if address.is_loopback or address.is_unspecified or address.is_multicast:
                    continue
                addresses.add((family, str(address), prefix))
            count += len(addresses)
            if count > 128:
                raise ValueError("network address limit")
            # Administrative UP and an assigned address do not imply a usable link.
            # Virtual interfaces often report UNKNOWN even when they work.
            operstate = device.get("operstate")
            link_state = {"UP": "up", "DOWN": "down", "LOWERLAYERDOWN": "down",
                          "NOTPRESENT": "down", "DORMANT": "pending", "TESTING": "pending"}.get(
                              operstate, "unknown") if isinstance(operstate, str) else "unknown"
            rows.append({"name": name, "linkState": link_state, "addresses": [
                {"family": family, "address": address, "prefix": prefix}
                for family, address, prefix in sorted(addresses)]})
        return {"interfaces": sorted(rows, key=lambda row: row["name"])}
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as error:
        raise BridgeError("network-unconfirmed", "네트워크 정보를 확인하지 못했습니다. 다시 확인하세요.") from error


def wifi(*, for_write=False):
    if not shutil.which("nmcli"):
        return None
    # NetworkManager reports the software switch as enabled even without any
    # Wi-Fi hardware; a desktop without it must not show a Wi-Fi tile.
    hardware, _, radio = quiet(["nmcli", "-t", "-f", "WIFI-HW,WIFI", "radio"]).strip().partition(":")
    if radio not in ("enabled", "disabled") or hardware == "missing":
        return None
    name, present, connected, connecting = "", False, False, False
    for line in quiet(["nmcli", "-t", "-f", "TYPE,STATE,CONNECTION", "device"]).splitlines():
        kind, _, rest = line.partition(":")
        state, _, connection = rest.partition(":")
        if kind != "wifi":
            continue
        present = True
        # "connected (externally)" and other "connected (...)" states still name a network.
        if state.startswith("connected"):
            connected = True
            if not name:
                name = NMCLI_ESCAPE.sub(r"\1", connection)
        elif state.startswith("connecting"):
            # "connecting (prepare)", "(need authentication)", "(getting IP configuration)", ...
            connecting = True
    if not present and not (for_write and hardware == "disabled"):
        return None
    enabled = radio == "enabled" and hardware != "disabled"
    # "blocked" is the hardware (rfkill) switch; a software "off" is just disabled.
    state = ("blocked" if hardware == "disabled" else "disconnected" if not enabled
             else "connected" if connected else "connecting" if connecting else "disconnected")
    result = {"enabled": enabled, "name": name, "state": state}
    if state == "connected":
        # NetworkManager's cached check for the whole host; it is not re-run here.
        connectivity = WIFI_CONNECTIVITY.get(quiet(["nmcli", "-t", "-f", "CONNECTIVITY", "general", "status"]).strip())
        if connectivity:
            result["connectivity"] = connectivity
    return result


def set_wifi(setting):
    try:
        output(["nmcli", "radio", "wifi", setting])
    except subprocess.CalledProcessError:
        # NetworkManager may reject the request outright when rfkill is active.
        current = wifi(for_write=True)
        if setting != "on" or current is None or current["enabled"]:
            raise
    else:
        current = wifi(for_write=True)
    if current is None:
        raise BridgeError("wifi-unavailable", "Wi-Fi 어댑터나 상태를 확인할 수 없습니다.")
    if current["enabled"] != (setting == "on"):
        if setting == "on":
            current["blocked"] = True
            current["state"] = "blocked"
            current.pop("connectivity", None)
            raise BridgeError("wifi-blocked", "Wi-Fi를 켜지 못했습니다. 비행기 모드나 무선 차단 스위치를 확인하세요.",
                              value={"wifi": current})
        raise BridgeError("wifi-not-disabled", "Wi-Fi를 끄지 못했습니다. 잠시 후 다시 시도하세요.",
                          value={"wifi": current})
    return {"wifi": current}


def valid_wifi_name(name):
    return isinstance(name, str) and 0 < len(name) <= 256 and not any(char in name for char in "\0\r\n")


def wifi_visible_signals():
    try:
        return output(["nmcli", "-t", "-f", "SSID,SIGNAL", "device", "wifi", "list", "--rescan", "no"], timeout=1)
    except (OSError, subprocess.SubprocessError):
        return ""


def wifi_list():
    # Independent, read-only observations. Keep the existing per-command
    # timeouts and never initiate a scan or a connection change here.
    with ThreadPoolExecutor(max_workers=2) as pool:
        profiles_read = pool.submit(quiet, ["nmcli", "-t", "-f", "NAME,TYPE,ACTIVE,UUID,ACTIVE-PATH", "connection", "show"])
        signals_read = pool.submit(wifi_visible_signals)
        listing = profiles_read.result()
        visible = signals_read.result()
    profiles = {}
    active_ids = {}
    active_paths = Counter()
    for line in listing.split("\n"):
        # Count every reported activation path, including other connection
        # types and malformed rows; sharing a path invalidates authority.
        path = line.rpartition(":")[2]
        if path.startswith(WIFI_ACTIVE_PREFIX):
            active_paths[path] += 1
        match = WIFI_PROFILE.fullmatch(line)
        if match:
            name = NMCLI_ESCAPE.sub(r"\1", match[1])
            if valid_wifi_name(name):
                profiles[name] = profiles.get(name, False) or match[2] == "yes"
                if match[2] == "yes":
                    active_ids.setdefault(name, []).append(wifi_disconnect_id(match[3], match[4]))
    signals = {}
    for line in visible.splitlines():
        match = re.fullmatch(r"((?:\\[\\:]|[^\\:\r\n])+):([0-9]+)", line)
        if match:
            name = NMCLI_ESCAPE.sub(r"\1", match[1])
            signal = int(match[2])
            signals[name] = max(signals.get(name, 0), signal)
    rows = []
    for name, active in sorted(profiles.items(), key=lambda row: (not row[1], not row[1] and row[0] not in signals,
                                                                  -signals.get(row[0], 0) if not row[1] else 0,
                                                                  row[0].casefold(), row[0])):
        row = {"name": name, "active": active}
        ids = active_ids.get(name, [])
        # Names are not identities. An ambiguous or incomplete observation
        # remains usable for display, but cannot authorize a disconnect.
        if (len(ids) == 1 and ids[0]
                and active_paths[WIFI_ACTIVE_PREFIX + ids[0].split("@", 1)[1]] == 1):
            row["disconnectId"] = ids[0]
        rows.append(row)
    return rows


def wifi_snapshot():
    """Refresh independent read-only Wi-Fi views after a completed action."""
    with ThreadPoolExecutor(max_workers=2) as pool:
        current = pool.submit(wifi)
        profiles = pool.submit(wifi_list)
        return current.result(), profiles.result()


def connect_wifi(name):
    if not valid_wifi_name(name):
        raise BridgeError("wifi-invalid-name", "저장된 Wi-Fi 이름을 확인하세요.")
    from wifi_nearby import wifi_profiles
    try:
        candidates = [uuid for uuid, label in wifi_profiles(output).items() if label == name]
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise BridgeError("wifi-connect-failed", "저장된 Wi-Fi를 확인하지 못했습니다. 목록을 다시 확인하세요.") from error
    if not candidates:
        raise BridgeError("wifi-connect-failed", "선택한 저장된 Wi-Fi가 사라졌습니다. 목록을 다시 확인하세요.")
    if len(candidates) != 1:
        raise BridgeError("wifi-connect-failed", "같은 이름의 Wi-Fi가 여러 개 있습니다. 인터넷 설정에서 선택하세요.")
    target = candidates[0]
    try:
        # Match the standalone daemon's unique-profile policy. Never let
        # nmcli choose a profile by an ambiguous display name.
        output(["nmcli", "connection", "up", "uuid", target], timeout=20)
    except (OSError, subprocess.SubprocessError) as error:
        raise BridgeError("wifi-connect-failed", "Wi-Fi에 연결하지 못했습니다. 인터넷 설정에서 네트워크를 확인하세요.") from error
    current, profiles = wifi_snapshot()
    # Reuse the active UUID/path identity already validated for disconnect.
    # A matching name (including on another adapter) is not confirmation.
    confirmed = any(profile["name"] == name and profile["active"]
                    and (token := WIFI_DISCONNECT_ID.fullmatch(profile.get("disconnectId", "")))
                    and token[1].lower() == target for profile in profiles)
    if not current or not current["enabled"] or not confirmed:
        raise BridgeError("wifi-connect-failed", "Wi-Fi 연결을 확인하지 못했습니다.", value={"wifi": current, "wifiList": profiles})
    return {"wifi": current, "wifiList": profiles}


def wifi_disconnect_id(uuid, path):
    if not isinstance(uuid, str) or not isinstance(path, str) or not path.startswith(WIFI_ACTIVE_PREFIX):
        return None
    token = uuid.lower() + "@" + path[len(WIFI_ACTIVE_PREFIX):]
    return token if WIFI_DISCONNECT_ID.fullmatch(token) else None


def active_wifi_ids():
    """Read a fresh, unambiguous active connection snapshot; never mask errors."""
    try:
        reply = output(["nmcli", "-t", "-f", "UUID,TYPE,ACTIVE-PATH", "connection", "show", "--active"])
    except (OSError, subprocess.SubprocessError) as error:
        raise BridgeError("wifi-disconnect-unconfirmed", "Wi-Fi 연결 상태를 확인하지 못했습니다. 다시 시도하세요.") from error
    result = set()
    seen = set()
    for line in reply.splitlines():
        fields = line.split(":")
        if len(fields) != 3:
            raise BridgeError("wifi-disconnect-unconfirmed", "Wi-Fi 연결 상태를 확인하지 못했습니다. 다시 시도하세요.")
        uuid, kind, path = fields
        token = wifi_disconnect_id(uuid, path)
        if not token or not kind or path in seen:
            raise BridgeError("wifi-disconnect-unconfirmed", "Wi-Fi 연결 상태를 확인하지 못했습니다. 다시 시도하세요.")
        seen.add(path)
        if kind == "802-11-wireless":
            result.add(token)
    return result


def disconnect_wifi(identifier):
    if not isinstance(identifier, str) or not WIFI_DISCONNECT_ID.fullmatch(identifier):
        raise BridgeError("wifi-invalid-id", "Wi-Fi 연결을 확인하세요.")
    identifier = identifier.lower()
    uuid, number = identifier.split("@")
    before = active_wifi_ids()
    if identifier not in before or sum(token.startswith(uuid + "@") for token in before) != 1:
        raise BridgeError("wifi-disconnect-stale", "선택한 Wi-Fi 연결이 변경되었습니다. 목록을 다시 확인하세요.")
    try:
        # Select this activation, not a new activation of the same profile.
        output(["nmcli", "--wait", "8", "connection", "down", "apath", WIFI_ACTIVE_PREFIX + number], timeout=10)
    except (OSError, subprocess.SubprocessError) as error:
        raise BridgeError("wifi-disconnect-unconfirmed", "Wi-Fi 연결 해제를 확인하지 못했습니다. 연결 상태를 확인하세요.") from error
    if any(token.startswith(uuid + "@") for token in active_wifi_ids()):
        raise BridgeError("wifi-disconnect-unconfirmed", "Wi-Fi 연결 해제를 확인하지 못했습니다. 연결 상태를 확인하세요.")
    current, profiles = wifi_snapshot()
    return {"wifi": current, "wifiList": profiles}


def bluetooth():
    if not shutil.which("bluetoothctl"):
        return None
    powered = re.search(r"^\s*Powered:\s*(yes|no)\s*$", quiet(["bluetoothctl", "show"]), re.MULTILINE)
    return {"enabled": powered[1] == "yes"} if powered else None


def bluetooth_addresses(filter_name):
    devices = {}
    for line in output(["bluetoothctl", "devices", filter_name]).split("\n"):
        prefix, _, rest = line.partition(" ")
        address, _, name = rest.partition(" ")
        if prefix == "Device" and MAC_ADDRESS.fullmatch(address):
            devices[address.upper()] = name.strip() or address.upper()
    return devices


def bt_devices():
    if not shutil.which("bluetoothctl"):
        return []
    try:
        # Both are independent, read-only BlueZ observations, as in wifi_list.
        # Keep the existing per-command timeout and reject incomplete results.
        with ThreadPoolExecutor(max_workers=2) as pool:
            paired_read = pool.submit(bluetooth_addresses, "Paired")
            connected_read = pool.submit(bluetooth_addresses, "Connected")
            paired = paired_read.result()
            connected = connected_read.result()
    except (OSError, subprocess.SubprocessError) as error:
        raise BridgeError("bt-list-failed", "페어링된 블루투스 기기를 읽지 못했습니다.") from error
    return [{"address": address, "name": paired[address], "connected": address in connected}
            for address in sorted(paired, key=lambda address: (address not in connected,
                                                               paired[address].casefold(), address))]


def change_bt_connection(verb, address):
    if not isinstance(address, str) or not MAC_ADDRESS.fullmatch(address):
        raise BridgeError("bt-invalid-address", "블루투스 기기 주소를 확인하세요.")
    message = ("블루투스 기기에 연결하지 못했습니다. 기기가 켜져 있는지 확인하세요." if verb == "connect"
               else "블루투스 연결을 끊지 못했습니다. 잠시 후 다시 시도하세요.")
    try:
        output(["bluetoothctl", verb, address], timeout=20)
        # Some bluetoothctl versions report a failed request with exit code 0.
        info = output(["bluetoothctl", "info", address])
    except (OSError, subprocess.SubprocessError) as error:
        raise BridgeError(f"bt-{verb}-failed", message) from error
    connected = re.search(r"^\s*Connected:[ \t]*(yes|no)[ \t]*$", info, re.MULTILINE)
    if not connected or (connected[1] == "yes") != (verb == "connect"):
        raise BridgeError(f"bt-{verb}-failed", message)
    return {"bluetooth": bluetooth(), "btDevices": bt_devices()}


DND = ["--file", "plasmanotifyrc", "--group", "DoNotDisturb", "--key", "Until"]


def dnd():
    if os.environ.get("MARSHMALLOW_STANDALONE") == "1":
        return None  # Owned by the native notification state, not plasmanotifyrc.
    # Plasma keeps "do not disturb until" in its notification settings and watches the file.
    if not (shutil.which("kreadconfig6") and shutil.which("kwriteconfig6")):
        return None
    try:
        until = output(["kreadconfig6", *DND]).strip()
    except (OSError, subprocess.SubprocessError):
        # A failed read is unknown, not "off": the switch must not claim DND is off.
        return None
    if not until:
        return {"enabled": False}
    try:
        # KConfig writes a date as "year,month,day,hour,minute,second".
        if "," in until:
            parts = [part.strip() for part in until.split(",")]
            # KConfig stores seconds as "second + msec / 1000", so only that field may be fractional.
            if (len(parts) != 6 or any(not re.fullmatch(r"[0-9]{1,4}", part) for part in parts[:5])
                    or not re.fullmatch(r"[0-9]{1,2}(\.[0-9]{1,6})?", parts[5])):
                return {"enabled": False}
            moment = datetime(*(int(part) for part in parts[:5]), int(float(parts[5])))
        else:
            moment = datetime.fromisoformat(until)
        return {"enabled": moment > datetime.now(moment.tzinfo)}
    except (ValueError, TypeError, OverflowError):
        return {"enabled": False}


def notifier():
    """Who answers org.freedesktop.Notifications: "shell", "plasma", another name, or ""."""
    comm = re.search(r"^Comm=(.*)$", quiet(["busctl", "--user", "--auto-start=no", "status",
                                             "org.freedesktop.Notifications"]), re.MULTILINE)
    name = comm[1].strip() if comm else ""
    return {"qs": "shell", "quickshell": "shell", "plasmashell": "plasma"}.get(name, name)


# Plasma only claims the notification service while one of its notification widgets is loaded.
# The shell adds its own widget to a panel-free desktop (desktop_history.py marks it
# createdBy=org.marshmallow), so handing over means removing those. A widget without
# the mark belongs to the user, including one left unmarked by an older version: it
# is never removed, and every desktop is inspected before anything is removed.
DROP_PLASMA_WIDGETS = """
(function () {
    const panelCount = panels().length;
    const managed = [];
    let unmanaged = 0;
    for (const desktop of desktops()) {
        for (const widget of desktop.widgets("org.kde.plasma.notifications")) {
            const group = widget.currentConfigGroup;
            widget.currentConfigGroup = ["Marshmallow"];
            const ours = widget.readConfig("createdBy", "") === "org.marshmallow";
            widget.currentConfigGroup = group;
            if (ours) managed.push(widget);
            else unmanaged += 1;
        }
    }
    if (unmanaged > 0) {
        print(JSON.stringify({status: "unmanaged", removed: 0, unmanaged: unmanaged, panels: panelCount}));
        return;
    }
    for (const widget of managed) widget.remove();
    print(JSON.stringify({status: "ready", removed: managed.length, panels: panelCount}));
})()
"""


def dropped_widgets(reply):
    """(status, removed, panels) from the script's JSON line; status is None when unreadable."""
    try:
        result = json.loads(reply)
    except (TypeError, ValueError):
        return None, None, None
    if not isinstance(result, dict) or result.get("status") not in ("ready", "unmanaged"):
        return None, None, None
    counts = [result.get(key) for key in ("removed", "panels")]
    if not all(isinstance(value, int) and not isinstance(value, bool) and value >= 0 for value in counts):
        return None, None, None
    return result["status"], *counts


def switch_notifier(target, *, startup=False):
    if target == "plasma":
        helper = SHELL_DIR / "notification-center/open_history.py"
        if not helper.is_file():
            raise ValueError("Notification helper unavailable")
        subprocess.run([sys.executable, str(helper), "--ensure"], capture_output=True, timeout=15, check=True)
        return
    if notifier() != "plasma":
        return
    status, removed, panels = dropped_widgets(dbus(
        "org.kde.plasmashell", "/PlasmaShell", "org.kde.PlasmaShell", "evaluateScript", "s", DROP_PLASMA_WIDGETS))
    if status is None:
        if startup:
            return
        # Without a readable answer nothing says which widgets are gone; never restart blind.
        raise BridgeError("plasma-widget-unknown", "알림 위젯의 상태를 확인하지 못해 셸 알림으로 바꾸지 않았습니다. "
                                                   "잠시 후 다시 시도하세요.")
    if status == "unmanaged":
        # Nothing was removed. Plasma keeps the service while the user's widget is loaded.
        if startup:
            return
        raise BridgeError("plasma-user-widget", "바탕 화면에 직접 추가한 Plasma 알림 위젯이 있어 셸 알림으로 바꾸지 않았습니다. "
                                                "위젯과 설정을 지키기 위해 그대로 두었습니다. 위젯을 직접 지운 뒤 다시 시도하세요.")
    # A running plasmashell keeps the service it already claimed. Restarting it lets the
    # waiting shell take over. Without the widget it does not claim the service again.
    # A panel's system tray hosts its own notifications applet, which the script cannot
    # reach: restarting then only flashes the desktop and Plasma claims the service again.
    if startup:
        # Every shell start runs this. Restart only when a widget was actually removed.
        if not removed:
            return
    elif removed == 0 and panels:
        raise BridgeError("plasma-panel", "Plasma 패널의 시스템 트레이가 알림을 표시하고 있습니다. "
                                          "시스템 트레이 설정에서 '알림' 항목을 끄거나 패널을 지운 뒤 다시 시도하세요.")
    if quiet(["systemctl", "--user", "is-active", "plasma-plasmashell.service"]).strip() != "active":
        if startup:
            return
        # plasmashell runs outside systemd (systemdBoot off, or restarted by hand).
        raise BridgeError("plasma-not-systemd", "Plasma를 다시 시작해야 셸 알림으로 바뀝니다. "
                                                "로그아웃했다가 다시 로그인한 뒤 다시 시도하세요.")
    subprocess.run(["systemctl", "--user", "restart", "plasma-plasmashell.service"],
                   capture_output=True, timeout=30, check=True)


def xdg_home(name, default):
    """The XDG spec and Qt ignore a relative value; so must every helper reading the same files."""
    value = os.environ.get(name)
    return Path(value) if value and Path(value).is_absolute() else Path.home() / default


def file_place(place):
    """Resolve one explicitly chosen user directory without scanning files."""
    keys = {"downloads": "DOWNLOAD", "documents": "DOCUMENTS", "pictures": "PICTURES",
            "desktop": "DESKTOP", "music": "MUSIC", "videos": "VIDEOS"}
    if place != "home" and place not in keys:
        raise BridgeError("place-invalid", "지원하지 않는 파일 위치입니다.")
    try:
        home = Path.home().resolve(strict=True)
        if not home.is_dir():
            raise ValueError("Missing home")
        if place == "home":
            folder = home
        else:
            configured = Path(output(["xdg-user-dir", keys[place]]).rstrip("\n"))
            if not configured.is_absolute():
                raise ValueError("Relative user directory")
            folder = configured.resolve(strict=True)
            # XDG disables a special directory by pointing it at HOME. A
            # user-dirs.dirs entry is user-editable, so like the desktop
            # shortcut helper only hand off a folder inside HOME.
            if folder == home or home not in folder.parents or not folder.is_dir():
                raise ValueError("Disabled, missing or outside user directory")
        return {"url": folder.as_uri()}
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        raise BridgeError("place-unavailable", "이 폴더를 찾지 못했습니다. 파일 관리자에서 위치를 확인하세요.") from error



def file_folder(value):
    """Resolve an explicitly entered literal directory confined to HOME.

    No scan, creation, file opening, command interpolation or URI decoding.
    """
    if (not isinstance(value, str) or not 0 < len(value) <= 4096
            or not value.startswith(("~/", "/")) or "//" in value or "\\" in value
            or ".." in value.split("/")
            or any(ord(c) < 32 or 127 <= ord(c) <= 159
                   or c in "\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
                   for c in value)):
        raise BridgeError("place-invalid", "홈 안의 폴더 경로를 입력하세요.")
    try:
        home = Path.home().resolve(strict=True)
        target = home / value[2:] if value.startswith("~/") else Path(value)
        folder = target.resolve(strict=True)
        if (not home.is_dir() or not folder.is_relative_to(home)
                or not folder.is_dir() or not os.access(folder, os.R_OK | os.X_OK)):
            raise ValueError("not an accessible home directory")
        return {"url": folder.as_uri()}
    except (OSError, RuntimeError, ValueError, UnicodeError) as error:
        raise BridgeError("place-unavailable", "이 폴더를 찾지 못했습니다. 파일 관리자에서 위치를 확인하세요.") from error


UDISKS = "org.freedesktop.UDisks2"
STORAGE_PREFIX = "/org/freedesktop/UDisks2/block_devices/"


def storage_digest(parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=True, separators=(",", ":")).encode("ascii")).hexdigest()


def storage_identity(path, block, drive_path, drive):
    """Optional identity evidence; never export raw UUIDs or drive identifiers."""
    def value(fields, key, signature):
        item = fields.get(key)
        return item.get("data") if isinstance(item, dict) and item.get("type") == signature else None
    block_id = value(block, "Id", "s")
    fs_uuid = value(block, "IdUUID", "s")
    drive_id = value(drive, "Id", "s")
    number = value(block, "DeviceNumber", "t")
    if not all(isinstance(item, str) and 0 < len(item) <= 1024 for item in (block_id, fs_uuid, drive_id)):
        return None
    if type(number) is not int or not 0 < number < 2**64:
        return None
    return storage_digest([path, drive_path, block_id, fs_uuid, drive_id, number])


def external_storage_rows(objects, username):
    """Translate a UDisks snapshot into bounded filesystem rows and optional action evidence."""
    if not isinstance(objects, dict) or len(objects) > 4096:
        raise ValueError("Invalid storage snapshot")
    rows = []
    prefix = STORAGE_PREFIX
    roots = (Path("/run/media") / username, Path("/media") / username)

    def prop(fields, key, signature):
        item = fields.get(key)
        if not isinstance(item, dict) or item.get("type") != signature or "data" not in item:
            raise ValueError("Invalid UDisks property")
        return item["data"]

    for path, fields in objects.items():
        if not isinstance(path, str) or not path.startswith(prefix):
            continue
        device = path[len(prefix):]
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", device) or not isinstance(fields, dict):
            continue
        block, filesystem = fields.get(UDISKS + ".Block"), fields.get(UDISKS + ".Filesystem")
        if not isinstance(block, dict) or not isinstance(filesystem, dict):
            continue
        if prop(block, "HintSystem", "b") is not False or prop(block, "HintIgnore", "b") is not False:
            continue
        drive_path = prop(block, "Drive", "o")
        if not isinstance(drive_path, str):
            raise ValueError("Invalid drive")
        drive = objects.get(drive_path, {}).get(UDISKS + ".Drive")
        if not isinstance(drive, dict):
            continue
        if prop(drive, "ConnectionBus", "s") != "usb" and prop(drive, "Removable", "b") is not True:
            continue
        if prop(drive, "MediaAvailable", "b") is not True:
            continue
        label = prop(block, "IdLabel", "s")
        points = prop(filesystem, "MountPoints", "aay")
        if not isinstance(label, str) or not isinstance(points, list):
            raise ValueError("Invalid filesystem")
        # Strip control/format characters, including bidi overrides.
        # Never include serials, UUIDs or raw paths in display text.
        label = "".join(ch if ch.isprintable() else " " for ch in label).strip()[:60] or device
        url = ""
        for raw in points:
            if not isinstance(raw, list) or not raw or raw[-1] != 0:
                raise ValueError("Invalid mount point")
            mount = bytes(raw[:-1])
            if not mount or b"\0" in mount:
                raise ValueError("Invalid mount point")
            folder = Path(os.fsdecode(mount))
            if not folder.is_absolute() or ".." in folder.parts:
                raise ValueError("Invalid mount point")
            # Only offer direct open under this user's standard automount roots,
            # and never for a path with control, format (bidi) or unpaired characters.
            safe = not any(unicodedata.category(ch)[0] == "C" for ch in str(folder))
            if not url and safe and any(root in folder.parents for root in roots):
                url = folder.as_uri()
        row = {"device": device, "label": label, "mounted": bool(points), "url": url}
        identity = storage_identity(path, block, drive_path, drive)
        if identity is not None:
            row["storageIdentity"] = identity
            if url:
                row["openToken"] = storage_digest([identity, "open", url])
            # Never unmount a multi-mount filesystem or another user's path.
            if len(points) == 1 and url:
                row["unmountToken"] = storage_digest([identity, url])
            elif not points:
                row["mountToken"] = storage_digest([identity, "mount"])
        rows.append(row)
    rows.sort(key=lambda row: (row["label"].casefold(), row["device"]))
    return {"rows": rows[:32], "truncated": len(rows) > 32}


def external_storage():
    try:
        raw = output(["busctl", "--system", "--auto-start=no", "--json=short", "call",
                      UDISKS, "/org/freedesktop/UDisks2", "org.freedesktop.DBus.ObjectManager",
                      "GetManagedObjects"])
        envelope = json.loads(raw)
        if envelope.get("type") != "a{oa{sa{sv}}}" or not isinstance(envelope.get("data"), list) or len(envelope["data"]) != 1:
            raise ValueError("Invalid storage response")
        return external_storage_rows(envelope["data"][0], pwd.getpwuid(os.getuid()).pw_name)
    except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.SubprocessError) as error:
        raise BridgeError("storage-unavailable", "외부 저장 장치를 확인하지 못했습니다. 파일 관리자에서 확인하세요.") from error


def handoff_file_manager(command):
    # Import lazily: most bridge requests never open a file manager.
    from capture import handoff_opener
    handoff_opener(command)


def launch_file_manager(kio_uri, gio_uri, unavailable, failed):
    """Hand one fixed URI to the file manager; never execute the target itself."""
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").casefold().split(":")
    kio = shutil.which("kioclient6") or shutil.which("kioclient")
    gio = shutil.which("gio")
    # On KDE use KIO; elsewhere use GIO if installed.
    # Do not try a second launcher after a failed/possibly accepted request.
    if kio and ("kde" in desktop or not gio):
        command = [kio, "exec", kio_uri]
    elif gio:
        command = [gio, "open", gio_uri]
    else:
        raise BridgeError(*unavailable)
    try:
        handoff_file_manager(command)
    except (OSError, subprocess.SubprocessError) as error:
        raise BridgeError(*failed) from error
    return {"requested": True}


def open_trash():
    """Delegate recovery to a trash-aware file manager, never edit its contents."""
    return launch_file_manager(
        "trash:/", "trash:///",
        ("trash-unavailable", "휴지통을 열 수 없습니다. 파일 관리자의 휴지통을 확인하세요."),
        ("trash-open-failed", "휴지통 열기 요청에 실패했습니다. 파일 관리자에서 다시 시도하세요."))


FILE_MANAGER_UNAVAILABLE = ("file-manager-unavailable", "파일 관리자를 열 수 없습니다. 기본 파일 관리자를 확인하세요.")


def open_external_storage(device, token):
    """Open only the filesystem and automount folder observed by the caller."""
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", device) or not re.fullmatch(r"[a-f0-9]{64}", token):
        raise BridgeError("storage-device", "지원하지 않는 장치 정보입니다.")
    row = next((row for row in external_storage()["rows"] if row["device"] == device), None)
    folder = None
    if row and row.get("openToken") == token and row["url"].startswith("file:///"):
        folder = Path(os.fsdecode(urllib.parse.unquote_to_bytes(row["url"][len("file://"):])))
    # The mount may have gone between the listing and this request.
    if folder is None or not os.path.ismount(folder):
        raise BridgeError("storage-changed", "장치 상태가 바뀌었습니다. 다시 확인하세요.")
    return launch_file_manager(row["url"], row["url"], FILE_MANAGER_UNAVAILABLE,
                               ("storage-open-failed", "폴더를 열지 못했습니다. 파일 관리자에서 확인하세요."))


def mount_external_storage(device, token):
    """Mount one observed external filesystem through UDisks defaults only."""
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", device) or not re.fullmatch(r"[a-f0-9]{64}", token):
        raise BridgeError("storage-device", "지원하지 않는 장치 정보입니다.")
    row = next((row for row in external_storage()["rows"] if row["device"] == device), None)
    if not row or row.get("mountToken") != token or not row.get("storageIdentity") or row["mounted"]:
        raise BridgeError("storage-changed", "장치 상태가 바뀌었습니다. 다시 확인하세요.")
    # No arbitrary mount path/options, privilege escalation, force or retry.
    # UDisks chooses the location and enforces its own authorization policy.
    try:
        output(["busctl", "--system", "--auto-start=no", "--allow-interactive-authorization=no",
                "call", UDISKS, STORAGE_PREFIX + device, UDISKS + ".Filesystem",
                "Mount", "a{sv}", "1", "auth.no_user_interaction", "b", "true"], timeout=20)
    except (OSError, subprocess.SubprocessError) as error:
        raise BridgeError("storage-mount-failed", "장치를 연결하지 못했습니다. 파일 관리자에서 다시 확인하세요.") from error
    try:
        listing = external_storage()
    except BridgeError as error:
        raise BridgeError("storage-mount-unconfirmed", "장치 연결 상태를 확인하지 못했습니다. 다시 확인하세요.") from error
    observed = next((item for item in listing["rows"] if item["device"] == device), None)
    if (not observed or observed.get("storageIdentity") != row["storageIdentity"]
            or not observed["mounted"] or not observed.get("unmountToken") or not observed["url"]):
        raise BridgeError("storage-mount-unconfirmed", "장치 연결 상태를 확인하지 못했습니다. 다시 확인하세요.")
    return listing


def unmount_external_storage(device, token):
    """Request one ordinary UDisks filesystem unmount, never force or power off."""
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", device) or not re.fullmatch(r"[a-f0-9]{64}", token):
        raise BridgeError("storage-device", "지원하지 않는 장치 정보입니다.")
    row = next((row for row in external_storage()["rows"] if row["device"] == device), None)
    if not row or row.get("unmountToken") != token or not row.get("storageIdentity"):
        raise BridgeError("storage-changed", "장치 상태가 바뀌었습니다. 다시 확인하세요.")
    # A single current user's automount was verified by external_storage_rows.
    # UDisks/Polkit remain responsible for authorization and busy filesystems.
    # No force option, no privileged fallback, no retry after a timeout.
    try:
        output(["busctl", "--system", "--auto-start=no", "--allow-interactive-authorization=no",
                "call", UDISKS, STORAGE_PREFIX + device, UDISKS + ".Filesystem",
                "Unmount", "a{sv}", "1", "auth.no_user_interaction", "b", "true"], timeout=20)
    except (OSError, subprocess.SubprocessError) as error:
        raise BridgeError("storage-unmount-failed", "마운트를 해제하지 못했습니다. 사용 중인 파일을 닫고 장치 상태를 다시 확인하세요.") from error
    # A method reply alone is not proof that this filesystem is unmounted.
    try:
        listing = external_storage()
    except BridgeError as error:
        raise BridgeError("storage-unmount-unconfirmed", "마운트 해제 상태를 확인하지 못했습니다. 장치를 빼지 말고 다시 확인하세요.") from error
    observed = next((item for item in listing["rows"] if item["device"] == device), None)
    if not observed or observed.get("storageIdentity") != row["storageIdentity"] or observed["mounted"]:
        raise BridgeError("storage-unmount-unconfirmed", "마운트 해제 상태를 확인하지 못했습니다. 장치를 빼지 말고 다시 확인하세요.")
    return listing


def open_file_manager():
    """Open the user's home folder, where the file manager offers safe removal."""
    home = Path.home()
    if not home.is_absolute() or not home.is_dir():
        raise BridgeError(*FILE_MANAGER_UNAVAILABLE)
    return launch_file_manager(home.as_uri(), home.as_uri(), FILE_MANAGER_UNAVAILABLE,
                               ("file-manager-open-failed", "파일 관리자를 열지 못했습니다. 기본 파일 관리자를 확인하세요."))


def desktop_shortcut(app_id):
    """Link a catalog desktop entry into the configured user's desktop, never overwrite."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,179}", app_id):
        raise BridgeError("shortcut-id", "지원하지 않는 앱 ID입니다.")
    name = app_id if app_id.endswith(".desktop") else app_id + ".desktop"
    home = Path.home().resolve()
    try:
        configured = Path(output(["xdg-user-dir", "DESKTOP"]).rstrip("\n"))
        desktop = configured.resolve(strict=True)
        if not configured.is_absolute() or not desktop.is_dir() or desktop == home or home not in desktop.parents:
            raise ValueError("Desktop is disabled or outside home")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise BridgeError("desktop-unavailable", "홈 폴더 안의 바탕 화면 위치를 찾지 못했습니다.") from error

    data_dirs = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    roots = [xdg_home("XDG_DATA_HOME", ".local/share")]
    roots += [Path(root) for root in data_dirs.split(":") if Path(root).is_absolute()]
    source = None
    for root in roots:
        candidate = root / "applications" / name
        # A higher-priority broken or hidden entry must never fall through to
        # another executable with the same desktop ID.
        if not os.path.lexists(candidate):
            continue
        try:
            if not candidate.is_file() or candidate.stat().st_size > 256 * 1024:
                raise ValueError("Not a regular desktop file")
            config = configparser.ConfigParser(interpolation=None, strict=False)
            config.read_string(candidate.read_text(encoding="utf-8"))
            entry = config["Desktop Entry"]
            if entry.get("Type") != "Application" or entry.get("Hidden", "").lower() == "true":
                raise ValueError("Unavailable application")
            source = candidate.resolve(strict=True)
        except (OSError, ValueError, KeyError, configparser.Error) as error:
            raise BridgeError("desktop-entry", "앱의 바로가기 파일을 읽지 못했습니다.") from error
        break
    if source is None:
        raise BridgeError("desktop-entry", "앱의 바로가기 파일을 찾지 못했습니다.")
    dest = "Marshmallow-" + name
    try:
        # dir_fd prevents a later path change from redirecting the link creation.
        fd = os.open(desktop, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.symlink(str(source), dest, dir_fd=fd)
        finally:
            os.close(fd)
    except FileExistsError:
        raise BridgeError("shortcut-exists", "이미 같은 이름의 바로가기가 있습니다. 기존 파일은 변경하지 않았습니다.")
    except OSError as error:
        raise BridgeError("shortcut-write", "바탕 화면에 바로가기를 만들지 못했습니다.") from error
    return {"created": True}


def shell_notifications():
    config = xdg_home("XDG_CONFIG_HOME", ".config") / "marshmallow-touch.json"
    try:
        return json.loads(config.read_text(encoding="utf-8")).get("shellNotifications") is True
    except (OSError, ValueError, AttributeError):
        return False


def home_storage():
    """Report the filesystem containing the user's home, not every mount.
    f_bavail excludes space reserved from unprivileged users; f_bfree does not.
    No directory walk, path, device name, privileged operation or file change.
    """
    try:
        home = Path.home()
        if not home.is_absolute():
            raise ValueError("Relative home")
        info = os.statvfs(home)
        block_size = info.f_frsize or info.f_bsize
        total = info.f_blocks * block_size
        available = info.f_bavail * block_size
        # The JSON consumer uses JavaScript safe integers.
        if not (block_size > 0 and 0 <= available <= total <= 2**53 - 1 and total > 0):
            raise ValueError("Invalid capacity")
    except (OSError, RuntimeError, ValueError) as error:
        raise BridgeError("storage-unavailable", "저장 공간을 확인하지 못했습니다. 다시 확인하세요.") from error
    return {"total": total, "available": available}


def storage_group_name(name):
    return (isinstance(name, str) and 0 < len(name) <= 255 and name not in (".", "..")
            and "/" not in name and not any(
                ord(c) < 32 or 127 <= ord(c) <= 159 or 0xd800 <= ord(c) <= 0xdfff
                or c in "\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
                for c in name))


def storage_group_token(home, root, kind, name, info):
    # Bind a row to its observed home and directory identity. No raw inode
    # or absolute home path is exposed in the breakdown reply.
    return storage_digest(["home-storage-group-v1", str(home), root.st_dev, root.st_ino,
                           kind, name, info.st_dev, info.st_ino, info.st_ctime_ns])


def open_storage_group(kind, name, token, *, home=None):
    """Open only the observed immediate home group; never execute a file."""
    if (kind not in ("folder", "files") or not isinstance(token, str)
            or not re.fullmatch(r"[0-9a-f]{64}", token)
            or (name != "" if kind == "files" else not storage_group_name(name))):
        raise BridgeError("storage-changed", "폴더 정보가 바뀌었습니다. 다시 확인하세요.")
    home = Path.home() if home is None else Path(home)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        if not home.is_absolute():
            raise ValueError("Relative home")
        resolved = home.resolve(strict=True)
        if resolved == Path("/"):
            raise ValueError("Refusing filesystem root")
        root_fd = os.open(resolved, flags)
        try:
            root = os.fstat(root_fd)
            if kind == "folder":
                child = os.open(name, flags, dir_fd=root_fd)
                try:
                    info = os.fstat(child)
                    if info.st_dev != root.st_dev:
                        raise ValueError("Different filesystem")
                finally:
                    os.close(child)
                target = resolved / name
            else:
                info = root
                target = resolved
            if storage_group_token(resolved, root, kind, name, info) != token:
                raise ValueError("Changed group")
            # Recheck pathname identity before passing a URI to the opener.
            current = target.lstat()
            if (current.st_dev, current.st_ino, current.st_ctime_ns) != (info.st_dev, info.st_ino, info.st_ctime_ns):
                raise ValueError("Changed path")
        finally:
            os.close(root_fd)
    except (OSError, RuntimeError, ValueError) as error:
        raise BridgeError("storage-changed", "폴더 정보가 바뀌었습니다. 다시 확인하세요.") from error
    return launch_file_manager(target.as_uri(), target.as_uri(), FILE_MANAGER_UNAVAILABLE,
                               ("storage-open-failed", "폴더를 열지 못했습니다. 파일 관리자에서 확인하세요."))


def home_storage_breakdown(home=None, *, max_entries=20000, seconds=3):
    """Bounded read-only allocated-byte estimate of immediate home groups.

    Use directory descriptors, do not follow symlinks or open file contents.
    Results are observations, not reclaimable bytes or filesystem totals.
    """
    home = Path.home() if home is None else Path(home)
    if not home.is_absolute() or home == Path("/"):
        raise BridgeError("storage-unavailable", "홈 폴더를 확인하지 못했습니다.")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK
    deadline = time.monotonic() + seconds
    scanned = 0
    partial = False
    stopped = False
    seen_dirs = set()
    rows = []

    def entries(fd):
        nonlocal scanned, partial, stopped
        try:
            with os.scandir(fd) as stream:
                for entry in stream:
                    if scanned >= max_entries or time.monotonic() >= deadline:
                        partial = stopped = True
                        return
                    scanned += 1
                    try:
                        yield entry.name, entry.stat(follow_symlinks=False)
                    except OSError:
                        partial = True
        except OSError:
            partial = True

    def allocated(info, seen_files):
        nonlocal partial
        identity = (info.st_dev, info.st_ino)
        if info.st_nlink > 1:
            if identity in seen_files:
                return 0
            seen_files.add(identity)
        size = info.st_blocks * 512
        if not 0 <= size <= 2**53 - 1:
            partial = True
            return 0
        return size

    def directory(name, expected, group, cache_depth):
        # Reuse only a bounded, pinned prefix. Every queued chain still has
        # its ancestor identities checked from the pinned home before use.
        nonlocal scanned, partial
        pending = [((name, expected.st_dev, expected.st_ino),)]
        cached = []
        try:
            while pending:
                if time.monotonic() >= deadline:
                    partial = True
                    return
                chain = pending.pop()
                common = 0
                while (common < min(len(cached), len(chain))
                       and cached[common][0] == chain[common]):
                    common += 1
                while len(cached) > common:
                    os.close(cached.pop()[1])
                owned = None
                children = []
                try:
                    fd = root
                    for index, component in enumerate(chain):
                        part, dev, ino = component
                        if index < common:
                            actual = os.stat(part, dir_fd=fd, follow_symlinks=False)
                            fd = cached[index][1]
                        else:
                            child = os.open(part, flags, dir_fd=fd)
                            if owned is not None:
                                os.close(owned)
                            owned = child
                            actual = os.fstat(child)
                            fd = child
                        if (not stat.S_ISDIR(actual.st_mode)
                                or (actual.st_dev, actual.st_ino) != (dev, ino)):
                            raise ValueError("Changed directory")
                        if index >= common and index < cache_depth:
                            cached.append((component, fd))
                            owned = None
                    identity = (actual.st_dev, actual.st_ino)
                    if identity in seen_dirs:
                        partial = True
                        continue
                    seen_dirs.add(identity)
                    with os.scandir(fd) as stream:
                        for entry in stream:
                            # Lookahead does not inspect metadata or spend budget.
                            yield True
                            scanned += 1
                            try:
                                info = entry.stat(follow_symlinks=False)
                            except OSError:
                                partial = True
                                continue
                            if info.st_dev != device:
                                continue
                            if stat.S_ISREG(info.st_mode):
                                group["bytes"] += allocated(info, group["seen"])
                            elif stat.S_ISDIR(info.st_mode):
                                if len(chain) >= 24:
                                    partial = True
                                    continue
                                children.append(chain + ((entry.name, info.st_dev, info.st_ino),))
                except (OSError, ValueError):
                    partial = True
                finally:
                    if owned is not None:
                        os.close(owned)
                # Retain children observed before an iteration error.
                # Depth-first within each group preserves prefix locality.
                pending.extend(reversed(children))
        finally:
            while cached:
                os.close(cached.pop()[1])

    try:
        resolved = home.resolve(strict=True)
        if resolved == Path("/"):
            raise ValueError("Refusing filesystem root")
        root = os.open(resolved, flags)
        try:
            root_info = os.fstat(root)
            device = root_info.st_dev
            seen_dirs.add((device, root_info.st_ino))
            direct = 0
            direct_seen = set()
            groups = []
            # Account for immediate files before a large subtree can consume
            # the shared scan budget. Pending groups are bounded by max_entries.
            for name, info in entries(root):
                if info.st_dev != device:
                    continue
                if stat.S_ISREG(info.st_mode):
                    direct += allocated(info, direct_seen)
                elif stat.S_ISDIR(info.st_mode):
                    if not storage_group_name(name):
                        partial = True
                        continue
                    groups.append((name, info))
            # At most 64 persistent scan descriptors across the batch.
            # Reserve two per cursor for the current directory and iterator;
            # spare slots can hold verified ancestor prefixes.
            import resource
            soft, _ = resource.getrlimit(resource.RLIMIT_NOFILE)
            fd_budget = 64
            if soft != resource.RLIM_INFINITY:
                try:
                    used = len(os.listdir('/proc/self/fd'))
                    fd_budget = max(2, min(fd_budget, soft - used - 2))
                except OSError:
                    fd_budget = 2
            batch_size = min(32, fd_budget // 2)
            # Reserve a proportional share for each remaining batch.
            for offset in range(0, len(groups), batch_size):
                # With no entry budget left, lookahead may still prove the
                # remaining groups empty. Once incompleteness is known, stop.
                if (stopped or time.monotonic() >= deadline
                        or (scanned >= max_entries and partial)):
                    partial = True
                    break
                batch = groups[offset:offset + batch_size]
                cache_depth = min(24, fd_budget // len(batch) - 2)
                remaining = len(groups) - offset
                budget_end = scanned + ((max_entries - scanned) * len(batch) + remaining - 1) // remaining
                states = []
                with ExitStack() as stack:
                    active = deque()
                    for name, info in batch:
                        if time.monotonic() >= deadline:
                            partial = True
                            break
                        group = {"bytes": 0, "seen": set()}
                        states.append((name, info, group))
                        cursor = directory(name, info, group, cache_depth)
                        stack.callback(cursor.close)
                        if next(cursor, False):
                            active.append(cursor)
                    while active and scanned < budget_end and time.monotonic() < deadline:
                        cursor = active.popleft()
                        if next(cursor, False):
                            active.append(cursor)
                    if active:
                        partial = True
                for name, info, group in states:
                    size = group["bytes"]
                    if 0 < size <= 2**53 - 1:
                        rows.append({"kind": "folder", "name": name, "bytes": size,
                                     "openToken": storage_group_token(resolved, root_info, "folder", name, info)})
                    elif size > 2**53 - 1:
                        partial = True
            if 0 < direct <= 2**53 - 1:
                rows.append({"kind": "files", "name": "", "bytes": direct,
                             "openToken": storage_group_token(resolved, root_info, "files", "", root_info)})
            elif direct > 2**53 - 1:
                partial = True
        finally:
            os.close(root)
    except (OSError, RuntimeError, ValueError) as error:
        raise BridgeError("storage-unavailable", "폴더별 용량을 확인하지 못했습니다.") from error
    rows.sort(key=lambda row: (-row["bytes"], row["kind"], row["name"]))
    return {"rows": rows[:8], "partial": partial, "scanned": scanned}


# Compositor magnification, not output scaling or a screenshot overlay.
MAGNIFIER_FACTORS = ("1", "1.25", "1.5", "2", "2.5", "3")


def magnifier_context():
    fmt = os.environ.get("MARSHMALLOW_HYPRLAND_FORMAT")
    signature = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
    if (os.environ.get("MARSHMALLOW_STANDALONE") != "1"
            or os.environ.get("MARSHMALLOW_COMPOSITOR") != "hyprland"
            or os.environ.get("MARSHMALLOW_MAGNIFIER_RESET") != "1"
            or not os.environ.get("WAYLAND_DISPLAY") or not signature
            or fmt not in ("conf", "lua") or not managed_session_request("probe")):
        raise BridgeError("magnifier-unavailable", "복귀 단축키가 있는 Hyprland 관리형 로그인 프로필이 필요합니다.")
    return fmt, signature, Path(os.environ["MARSHMALLOW_SESSION_CONTROL"])


def magnifier_read(fmt):
    option = "cursor.zoom_factor" if fmt == "lua" else "cursor:zoom_factor"
    value = json.loads(output(["hyprctl", "-j", "getoption", option]))
    if not isinstance(value, dict):
        raise ValueError("invalid zoom option")
    factor = value.get("float")
    if type(factor) not in (int, float) or not 1 <= factor <= 100:
        raise ValueError("invalid zoom factor")
    return {"factor": factor}


def magnifier_request(target=None, expected=None):
    try:
        fmt, signature, endpoint = magnifier_context()
        if target is None:
            return magnifier_read(fmt)
        if target not in MAGNIFIER_FACTORS or not isinstance(expected, str) or len(expected) > 32:
            raise BridgeError("magnifier-choice", "확대 배율을 다시 선택하세요.")
        previous = float(expected)
        if not 1 <= previous <= 100:
            raise BridgeError("magnifier-choice", "현재 확대 배율을 다시 확인하세요.")
        # Same private login as the managed display-control path. Do not
        # overlap a display transaction while its confirmation is pending.
        fd = os.open(endpoint.parent / "output.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1 or info.st_mode & 0o077:
                raise ValueError("unsafe output lock")
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            before = magnifier_read(fmt)
            if before["factor"] != previous:
                raise BridgeError("magnifier-changed", "화면 확대 상태가 바뀌었습니다. 다시 선택하세요.", value=before)
            if magnifier_context() != (fmt, signature, endpoint):
                raise BridgeError("magnifier-changed", "로그인 세션이 바뀌었습니다.")
            if float(target) == previous:
                return before
            # Only an allowlisted literal can reach either parser.
            command = (["hyprctl", "eval", "hl.config({ cursor = { zoom_factor = " + target + " } })"]
                       if fmt == "lua" else ["hyprctl", "keyword", "cursor:zoom_factor", target])
            try:
                if output(command).strip() != "ok":
                    raise ValueError("magnifier command rejected")
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                try:
                    observed = magnifier_read(fmt)
                except (OSError, ValueError, subprocess.SubprocessError):
                    observed = None
                raise BridgeError("magnifier-write", "확대 요청을 확인하지 못했습니다. 새로 고침하세요.", value=observed) from error
            after = magnifier_read(fmt)
            if after["factor"] != float(target):
                raise BridgeError("magnifier-unconfirmed", "변경된 배율을 확인하지 못했습니다. 다시 선택하세요.", value=after)
            return after
        finally:
            os.close(fd)
    except BridgeError:
        raise
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        raise BridgeError("magnifier-unavailable", "화면 확대를 사용할 수 없습니다. Hyprland 연결 상태를 확인하세요.") from error


def status(skip=()):
    # Each probe is a separate CLI with its own 4 s limit. bluetoothctl waits
    # for a missing bluetoothd and nmcli for a stopped NetworkManager, so run
    # them side by side: one slow tool no longer stalls the others in turn.
    probes = {"sound": volume, "mic": microphone, "brightness": brightness, "wifi": wifi, "bluetooth": bluetooth,
              "dnd": dnd, "notifier": notifier}
    with ThreadPoolExecutor(max_workers=len(probes)) as pool:
        futures = {key: pool.submit(probe) for key, probe in probes.items() if key not in skip}
        return {key: futures[key].result() if key in futures else None for key in probes}


SCREENSAVER = "org.freedesktop.ScreenSaver"


def screensaver_binding(context):
    """Resolve the running locker to the same logind session as this shell."""
    if not context:
        return None
    try:
        owner = dbus("org.freedesktop.DBus", "/org/freedesktop/DBus",
                     "org.freedesktop.DBus", "GetNameOwner", "s", SCREENSAVER)
        if not isinstance(owner, str) or not re.fullmatch(r":[0-9]+\.[0-9]+", owner):
            return None
        pid = dbus("org.freedesktop.DBus", "/org/freedesktop/DBus",
                   "org.freedesktop.DBus", "GetConnectionUnixProcessID", "s", owner)
        if type(pid) is not int or not 0 < pid <= 2**32-1:
            return None
        path = system_bus_scalar(["call", context[0], LOGIN1_PATH, LOGIN1_MANAGER,
                                  "GetSessionByPID", "u", str(pid)], "o")
        return owner if path == context[1] else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def screensaver_active(owner):
    return dbus(owner, "/ScreenSaver", SCREENSAVER, "GetActive")


def screensaver_confirmed(owner, context):
    return screensaver_binding(context) == owner and screensaver_active(owner) is True


def standalone_locker(*, session_probe=None):
    """Select one known locker. Never invoke a desktop-wide logout service."""
    if not os.environ.get("WAYLAND_DISPLAY"):
        return None
    choice = os.environ.get("MARSHMALLOW_LOCKER", "")
    backend = os.environ.get("MARSHMALLOW_COMPOSITOR", "")
    if choice not in ("", "kwin", "swaylock"):
        return None
    if choice == "kwin" or (not choice and backend == "kwin"):
        if backend != "kwin":
            return None
        try:
            owner = screensaver_binding((session_probe or local_session)())
            if owner and type(screensaver_active(owner)) is bool:
                return ("kwin", owner)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        # On KWin, do not automatically switch to a second locking service.
        return None
    if backend in ("wayfire", "labwc", "hyprland", "niri", "kwin"):
        executable = shutil.which("swaylock")
        if executable:
            return ("swaylock", executable)
    return None


def lock_color(value):
    if not isinstance(value, str) or not re.fullmatch(r"#?[0-9a-fA-F]{6}", value):
        raise ValueError("invalid lock screen color")
    return value.lstrip("#")


def lock_standalone(background="f9eef1", ring="a64368", *, locker=None, context=None, before_lock=None):
    if locker is None:
        locker = standalone_locker()
    if locker is None:
        raise BridgeError("lock-unavailable", "이 세션에서 사용할 수 있는 잠금 도구를 찾지 못했습니다.")
    try:
        if locker[0] == "kwin":
            owner = locker[1]
            context = local_session() if context is None else context
            if screensaver_binding(context) != owner:
                raise BridgeError("lock-unconfirmed", "현재 로그인 세션의 잠금 서비스인지 확인하지 못했습니다.")
            if screensaver_active(owner) is True:
                return
            if before_lock is not None:
                before_lock()
            dbus(owner, "/ScreenSaver", SCREENSAVER, "Lock")
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                if screensaver_confirmed(owner, context):
                    return
                time.sleep(0.15)
            raise BridgeError("lock-unconfirmed", "잠금 상태를 확인하지 못했습니다.")
        # swaylock --daemonize returns only after the compositor locks.
        # Do not pipe stdout/stderr into the helper: the detached locker may
        # inherit those descriptors. Do not implement an insecure QML cover.
        argv = [locker[1], "--daemonize", "--color", lock_color(background),
                "--ring-color", lock_color(ring)]
        if before_lock is not None:
            before_lock()
        subprocess.run(argv, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       start_new_session=True, check=True, timeout=8)
    except BridgeError:
        raise
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise BridgeError("lock-unconfirmed", "잠금 요청을 확인하지 못했습니다. 컴포지터 및 잠금 도구를 확인하세요.") from error


def lock_session():
    """Lock the screen. Without a session ID, loginctl resolves the caller's session,
    which a systemd user unit (Plasma's autostart) does not have before systemd 256."""
    attempts = []
    session = os.environ.get("XDG_SESSION_ID", "")
    if re.fullmatch(r"[\w-]{1,64}", session):
        attempts.append(["loginctl", "lock-session", session])
    attempts.append(["busctl", "--user", "call", "org.freedesktop.ScreenSaver", "/ScreenSaver",
                     "org.freedesktop.ScreenSaver", "Lock"])
    attempts.append(["loginctl", "lock-session"])
    for index, command in enumerate(attempts):
        try:
            output(command)
            return
        except (OSError, subprocess.SubprocessError):
            if index == len(attempts) - 1:
                raise


def percent(text):
    if not re.fullmatch(r"\d{1,3}", text) or int(text) > 100:
        raise ValueError("Level out of range")
    return int(text)


def shortcut_names():
    names = dbus("org.kde.kglobalaccel", "/component/kwin", "org.kde.kglobalaccel.Component", "shortcutNames")
    if not isinstance(names, list):
        raise ValueError("Invalid shortcut list")
    return [name for name in names if isinstance(name, str)]


def managed_session_reply(command):
    """Only contact the supervisor socket inherited from the generated session."""
    if command not in ("probe", "logout", "status"):
        return None
    runtime = os.environ.get("XDG_RUNTIME_DIR", "")
    endpoint = os.environ.get("MARSHMALLOW_SESSION_CONTROL", "")
    if not runtime or not endpoint:
        return None
    path = Path(endpoint)
    try:
        if (not path.is_absolute() or path.name != "control"
                or not path.parent.name.startswith("mm-session-")
                or path.parent.parent != Path(runtime)
                or path.parent.is_symlink() or path.is_symlink()):
            return None
        parent, info = path.parent.stat(), path.stat()
        if (parent.st_uid != os.getuid() or parent.st_mode & 0o077
                or info.st_uid != os.getuid() or not stat.S_ISSOCK(info.st_mode)):
            return None
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            expires=time.monotonic()+1
            client.settimeout(1)
            client.connect(endpoint)
            # The endpoint is private; also verify the connected peer UID.
            import struct
            _, uid, _ = struct.unpack("3i", client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")))
            if uid != os.getuid():
                return None
            client.sendall((command + "\n").encode("ascii"))
            reply=bytearray()
            while len(reply)<32:
                remaining=expires-time.monotonic()
                if remaining<=0:
                    return None
                client.settimeout(remaining)
                chunk=client.recv(32-len(reply))
                if not chunk:
                    return None
                reply.extend(chunk)
                if b"\n" in reply:
                    return bytes(reply) if bytes(reply) in (b"ready\n",b"accepted\n",b"denied\n",b"stopping\n",b"stalled\n") else None
            return None
    except OSError:
        return None


def managed_session_request(command):
    if command not in ("probe","logout"):
        return False
    return managed_session_reply(command) == (b"ready\n" if command == "probe" else b"accepted\n")


def managed_session_state():
    if not os.environ.get("MARSHMALLOW_SESSION_CONTROL"):
        return "unmanaged"
    reply=managed_session_reply("status")
    return {b"ready\n":"ready",b"stopping\n":"stopping",b"stalled\n":"stalled"}.get(reply,"unavailable")


LOGIN1 = "org.freedesktop.login1"
LOGIN1_PATH = "/org/freedesktop/login1"
LOGIN1_MANAGER = LOGIN1 + ".Manager"
LOGIN1_SESSION = LOGIN1 + ".Session"


def system_bus_scalar(command, signature):
    reply = json.loads(output(["busctl", "--system", "--auto-start=no", "--json=short", *command]))
    if not isinstance(reply, dict) or reply.get("type") != signature:
        raise ValueError("unexpected system bus reply")
    value = reply.get("data")
    if isinstance(value, list):
        if len(value) != 1:
            raise ValueError("unexpected system bus arguments")
        value = value[0]
    return value


def local_session():
    """Resolve this process to an active, local session on one logind owner."""
    try:
        owner = system_bus_scalar(["call", "org.freedesktop.DBus", "/org/freedesktop/DBus",
                                   "org.freedesktop.DBus", "GetNameOwner", "s", LOGIN1], "s")
        if not isinstance(owner, str) or not re.fullmatch(r":[0-9]+\.[0-9]+", owner):
            return None
        path = system_bus_scalar(["call", owner, LOGIN1_PATH, LOGIN1_MANAGER, "GetSessionByPID", "u", str(os.getpid())], "o")
        if not isinstance(path, str) or not re.fullmatch(r"/org/freedesktop/login1/session/[A-Za-z0-9_]+", path):
            return None
        for name, expected in (("Active", True), ("Remote", False)):
            if system_bus_scalar(["get-property", owner, path, LOGIN1_SESSION, name], "b") is not expected:
                return None
        return (owner, path)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


POWER_METHODS = {"reboot": "Reboot", "poweroff": "PowerOff"}


def can_power(context, method):
    if not context:
        return False
    try:
        return system_bus_scalar(["call", context[0], LOGIN1_PATH, LOGIN1_MANAGER, "Can" + method], "s") == "yes"
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def power_actions():
    context = local_session()
    return [action for action, method in POWER_METHODS.items() if can_power(context, method)]


def capability_power_actions(context, *, include_suspend):
    """Read independent permissions on one pinned owner for display only."""
    if not context:
        return []
    methods = {"suspend": "Suspend", **POWER_METHODS} if include_suspend else POWER_METHODS
    with ThreadPoolExecutor(max_workers=len(methods)) as pool:
        futures = {action: pool.submit(can_power, context, method) for action, method in methods.items()}
        return [action for action in methods if futures[action].result()]


def suspend_context():
    context = local_session()
    return context if can_power(context, "Suspend") else None


SWAYLOCK_READY_TIMEOUT = 8


def start_swaylock_for_suspend(executable, background="f9eef1", ring="a64368"):
    """Wait for the actual lock notification and retain the foreground child."""
    try:
        background, ring = lock_color(background), lock_color(ring)
        # Use an anonymous regular file, not a pipe: a late readiness write
        # after helper timeout must not cause SIGPIPE in a possible live locker.
        with tempfile.TemporaryFile() as ready:
            fd = ready.fileno()
            # Ignore config for this transaction so it cannot enable daemonize
            # or override the readiness FD. Manual lock keeps its usual config.
            child = subprocess.Popen([executable, "--config", "/dev/null", "--ready-fd", str(fd),
                                      "--color", background, "--ring-color", ring],
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, start_new_session=True, pass_fds=(fd,))
            deadline = time.monotonic() + SWAYLOCK_READY_TIMEOUT
            while True:
                if child.poll() is not None:
                    raise BridgeError("lock-unconfirmed", "잠금 도구가 준비 신호를 보내기 전에 종료했습니다.")
                signal_bytes = os.pread(fd, 2, 0)
                if signal_bytes:
                    if signal_bytes == b"\n" and child.poll() is None:
                        return child
                    raise BridgeError("lock-unconfirmed", "잠금 준비 신호를 확인하지 못했습니다.")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise BridgeError("lock-unconfirmed", "잠금 준비 시간이 초과되었습니다. 잠금은 유지될 수 있습니다.")
                time.sleep(min(0.05, remaining))
    except BridgeError:
        raise
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise BridgeError("lock-unconfirmed", "잠금 도구의 준비 신호를 확인하지 못했습니다.") from error
    # Never terminate an uncertain or confirmed locker just to recover an
    # error: the compositor may already have locked the session.


def lock_and_suspend(*colors):
    # Recheck the session and locker when the user confirms.
    locker = standalone_locker()
    if not locker or not managed_session_request("probe"):
        raise BridgeError("suspend-unavailable", "관리 세션과 지원되는 잠금 도구가 필요합니다.")
    endpoint = Path(os.environ["MARSHMALLOW_SESSION_CONTROL"])
    context = suspend_context()
    if context is None:
        raise BridgeError("suspend-unavailable", "현재 세션에서 절전 권한을 확인하지 못했습니다.")
    try:
        fd = os.open(endpoint.parent / "suspend.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, 0o600)
        try:
            metadata = os.fstat(fd)
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid() or metadata.st_nlink != 1 or metadata.st_mode & 0o077:
                raise ValueError("invalid suspend lock")
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            # Keep the exact swaylock child alive through the final recheck.
            # For KWin retain the pinned ScreenSaver identity instead.
            lock_process = None
            if locker[0] == "swaylock":
                lock_process = start_swaylock_for_suspend(locker[1], *colors)
            else:
                lock_standalone(*colors, locker=locker, context=context)
            if not managed_session_request("probe") or suspend_context() != context:
                raise BridgeError("suspend-unavailable", "잠금 이후 세션 또는 절전 권한이 변경되었습니다.")
            if locker[0] == "kwin" and not screensaver_confirmed(locker[1], context):
                raise BridgeError("suspend-unconfirmed", "절전 직전에 현재 세션의 잠금 상태를 확인하지 못했습니다.")
            if lock_process is not None and lock_process.poll() is not None:
                raise BridgeError("suspend-unconfirmed", "절전 직전에 잠금 도구가 종료되었습니다.")
            owner, _ = context
            output(["busctl", "--system", "--allow-interactive-authorization=no", "--auto-start=no", "call", owner, LOGIN1_PATH, LOGIN1_MANAGER, "Suspend", "b", "false"], timeout=10)
        finally:
            os.close(fd)
    except BridgeError:
        raise
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise BridgeError("suspend-unconfirmed", "절전 요청을 확인하지 못했습니다. 잠금은 유지될 수 있습니다.") from error


def native_lock_state():
    """Ask this shell's Marshmallow lock (standalone/LockRouter.qml) for its state.

    Only "secure" (compositor-confirmed ext-session-lock) counts as locked.
    A missing shell, a timeout or any other answer is treated as unlocked.
    """
    try:
        result = subprocess.run(["qs", "ipc", "--path", str(SHELL_DIR / "shell.qml"), "call", "marshmallow", "lockState"],
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return "unavailable"
    state = result.stdout.strip() if result.returncode == 0 else ""
    return state if state in ("secure", "pending", "unlocked", "unavailable") else "unavailable"


def suspend_after_native_lock():
    """Suspend only while the shell's native lock is confirmed secure.

    The shell locks first and calls this after WlSessionLock.secure. The lock
    is rechecked over IPC right before Suspend, like the swaylock child.
    """
    if os.environ.get("MARSHMALLOW_COMPOSITOR") == "kwin" or not managed_session_request("probe"):
        raise BridgeError("suspend-unavailable", "관리 세션에서만 잠금 후 절전할 수 있습니다.")
    endpoint = Path(os.environ["MARSHMALLOW_SESSION_CONTROL"])
    context = suspend_context()
    if context is None:
        raise BridgeError("suspend-unavailable", "현재 세션에서 절전 권한을 확인하지 못했습니다.")
    try:
        fd = os.open(endpoint.parent / "suspend.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, 0o600)
        try:
            metadata = os.fstat(fd)
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid() or metadata.st_nlink != 1 or metadata.st_mode & 0o077:
                raise ValueError("invalid suspend lock")
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if native_lock_state() != "secure":
                raise BridgeError("suspend-unconfirmed", "잠금 상태를 확인하지 못해 절전하지 않았습니다.")
            if not managed_session_request("probe") or suspend_context() != context:
                raise BridgeError("suspend-unavailable", "잠금 이후 세션 또는 절전 권한이 변경되었습니다.")
            if native_lock_state() != "secure":
                raise BridgeError("suspend-unconfirmed", "절전 직전에 잠금 상태를 확인하지 못했습니다.")
            owner, _ = context
            output(["busctl", "--system", "--allow-interactive-authorization=no", "--auto-start=no", "call", owner, LOGIN1_PATH, LOGIN1_MANAGER, "Suspend", "b", "false"], timeout=10)
        finally:
            os.close(fd)
    except BridgeError:
        raise
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise BridgeError("suspend-unconfirmed", "절전 요청을 확인하지 못했습니다. 잠금은 유지됩니다.") from error


# timedatectl exposes stable properties and the installed zone catalog. The
# service owns the system settings; never edit /etc or bypass its authorization.
TIME_ZONE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_+.-]*(?:/[A-Za-z0-9_][A-Za-z0-9_+.-]*){0,7}\Z")
TIME_FIELDS = ("Timezone", "CanNTP", "NTP", "NTPSynchronized")


def valid_time_zone(value):
    return isinstance(value, str) and len(value) <= 128 and TIME_ZONE.fullmatch(value) is not None


def time_snapshot():
    # The current clock state and installed zone catalog are independent reads.
    # Join both before any write; every snapshot still reads fresh values.
    with ThreadPoolExecutor(max_workers=2) as pool:
        state = pool.submit(output, ["timedatectl", "--no-ask-password", "--all",
                                     *["--property=" + key for key in TIME_FIELDS], "show"])
        catalog = pool.submit(output, ["timedatectl", "--no-ask-password", "list-timezones"])
        raw = state.result()
        zone_text = catalog.result()
    fields = {}
    for line in raw.splitlines():
        key, sep, value = line.partition("=")
        if not sep or key not in TIME_FIELDS or key in fields:
            raise ValueError("invalid timedate property")
        fields[key] = value
    if set(fields) != set(TIME_FIELDS) or not valid_time_zone(fields["Timezone"]) or any(fields[key] not in ("yes", "no") for key in TIME_FIELDS[1:]):
        raise ValueError("invalid timedate state")
    zones = zone_text.splitlines()
    if not zones or len(zones) > 1024 or not all(valid_time_zone(zone) for zone in zones):
        raise ValueError("invalid zone list")
    return {"zone": fields["Timezone"], "canNtp": fields["CanNTP"] == "yes", "ntp": fields["NTP"] == "yes",
            "synchronized": fields["NTPSynchronized"] == "yes", "zones": sorted(set(zones))}


def time_settings(kind=None, target=None, expected=None):
    if os.environ.get("MARSHMALLOW_STANDALONE") != "1":
        raise BridgeError("time-unavailable", "독립 세션에서만 이 시간 설정을 사용할 수 있습니다.")
    try:
        if kind is None:
            return time_snapshot()
        if kind == "zone":
            if not valid_time_zone(target) or not valid_time_zone(expected):
                raise BridgeError("time-choice", "시간대를 다시 선택하세요.")
        elif kind == "ntp":
            if target not in ("on", "off") or expected not in ("on", "off"):
                raise BridgeError("time-choice", "자동 시간 동기화 상태를 다시 확인하세요.")
        else:
            raise BridgeError("time-choice", "지원하지 않는 시간 설정입니다.")
        runtime = Path(os.environ.get("XDG_RUNTIME_DIR", ""))
        if not runtime.is_absolute():
            raise ValueError("missing runtime directory")
        info = runtime.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("invalid runtime directory")
        fd = os.open(runtime / "marshmallow-time-settings.lock",
                     os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1 or info.st_mode & 0o077:
                raise ValueError("invalid lock")
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            before = time_snapshot()
            actual = before["zone"] if kind == "zone" else ("on" if before["ntp"] else "off")
            if actual != expected:
                raise BridgeError("time-changed", "시간 설정이 바뀌었습니다. 다시 선택하세요.", value=before)
            if (kind == "zone" and target not in before["zones"]) or (kind == "ntp" and not before["canNtp"]):
                raise BridgeError("time-choice", "이 시간 설정을 사용할 수 없습니다.", value=before)
            if target == expected:
                return before
            command = ["set-timezone", target] if kind == "zone" else ["set-ntp", "true" if target == "on" else "false"]
            try:
                output(["timedatectl", "--no-ask-password", *command], timeout=8)
            except (OSError, subprocess.SubprocessError) as error:
                try:
                    observed = time_snapshot()
                except (OSError, ValueError, subprocess.SubprocessError):
                    observed = None
                raise BridgeError("time-write", "시간 설정을 변경하지 못했습니다. 시스템 권한과 서비스 상태를 확인하세요.", value=observed) from error
            after = time_snapshot()
            actual = after["zone"] if kind == "zone" else ("on" if after["ntp"] else "off")
            if actual != target:
                raise BridgeError("time-unconfirmed", "변경 결과를 확인하지 못했습니다. 새로 고침하세요.", value=after)
            return after
        finally:
            os.close(fd)
    except BridgeError:
        raise
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise BridgeError("time-unavailable", "시간 설정을 확인하지 못했습니다. 시스템 서비스와 권한을 확인한 뒤 새로 고침하세요.") from error


def capture_available():
    """Check only the selected capture backend, without starting a portal."""
    if (os.environ.get("MARSHMALLOW_STANDALONE") == "1"
            and os.environ.get("MARSHMALLOW_CAPTURE_BACKEND") == "portal"):
        from portal_picker import screenshot_available
        return screenshot_available()
    if os.environ.get("MARSHMALLOW_STANDALONE") == "1" and os.environ.get("MARSHMALLOW_COMPOSITOR") != "kwin":
        return bool(shutil.which("grim") and shutil.which("slurp"))
    return bool(shutil.which("spectacle"))


# One explicitly selected association per write. Do not silently change other
# extensions, both browser schemes, or reset a user's MIME configuration.
DEFAULT_APP_TYPES = frozenset({
    "x-scheme-handler/https", "x-scheme-handler/http", "x-scheme-handler/mailto",
    "inode/directory", "application/pdf", "text/plain", "image/jpeg", "image/png",
    "audio/mpeg", "video/mp4",
})
DEFAULT_APP_ID = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.+-]{0,247}\.desktop\Z")


def default_app_id(app):
    if app is None:
        return ""
    value = app.get_id()
    if not isinstance(value, str) or not DEFAULT_APP_ID.fullmatch(value):
        raise BridgeError("association-id", "기본 앱의 식별자를 확인하지 못했습니다.")
    return value


def default_app_row(app):
    key = default_app_id(app)
    # Plain text only; discard control/bidi characters in desktop labels.
    name = app.get_display_name() or key
    name = "".join(ch for ch in name if unicodedata.category(ch) not in ("Cc", "Cf", "Cs")).strip()[:160]
    return {"id": key, "label": name or key}


def default_app_snapshot(api, mime):
    scheme = mime.startswith("x-scheme-handler/")
    current = api.get_default_for_type(mime, scheme)
    rows, apps = [], {}
    for app in api.get_recommended_for_type(mime):
        try:
            row = default_app_row(app)
        except BridgeError:
            continue
        if row["id"] in apps or not app.should_show() or (scheme and not app.supports_uris()):
            continue
        apps[row["id"]] = app
        rows.append(row)
    rows.sort(key=lambda row: (row["label"].casefold(), row["id"]))
    return {"mime": mime, "current": default_app_row(current) if current is not None else None,
            "apps": rows[:100]}, apps


def default_app_api():
    try:
        from gi.repository import Gio
        return Gio.AppInfo
    except (ImportError, ValueError) as error:
        raise BridgeError("association-unavailable", "기본 앱 설정에는 GIO와 Python GObject가 필요합니다.") from error


def default_app_request(mime, choice=None, expected=None):
    if mime not in DEFAULT_APP_TYPES:
        raise BridgeError("association-type", "지원하는 파일 형식을 선택하세요.")
    api = default_app_api()
    if choice is None:
        try:
            return default_app_snapshot(api, mime)[0]
        except BridgeError:
            raise
        except Exception as error:
            raise BridgeError("association-unavailable", "기본 앱을 확인하지 못했습니다. 다시 시도하세요.") from error
    if (not isinstance(choice, str) or not DEFAULT_APP_ID.fullmatch(choice)
            or not isinstance(expected, str) or (expected and not DEFAULT_APP_ID.fullmatch(expected))):
        raise BridgeError("association-id", "연결 프로그램을 다시 선택하세요.")
    # Serialize Marshmallow writes across screens/processes, without locking
    # or editing the actual mimeapps.list (GIO owns that configuration).
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR", ""))
    try:
        if not runtime.is_absolute():
            raise ValueError("missing runtime")
        info = runtime.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("unsafe runtime")
        fd = os.open(runtime / "marshmallow-default-apps.lock",
                     os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1 or info.st_mode & 0o077:
                raise ValueError("unsafe lock")
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            snapshot, apps = default_app_snapshot(api, mime)
            current = snapshot["current"]
            if (current["id"] if current else "") != expected or choice not in {row["id"] for row in snapshot["apps"]}:
                raise BridgeError("association-changed", "기본 앱 또는 후보가 바뀌었습니다. 새로 고침한 뒤 다시 선택하세요.")
            if choice != expected:
                if not apps[choice].set_as_default_for_type(mime):
                    raise BridgeError("association-write", "기본 앱을 변경하지 못했습니다.")
            result, _ = default_app_snapshot(api, mime)
            if not result["current"] or result["current"]["id"] != choice:
                raise BridgeError("association-unconfirmed", "변경 결과를 확인하지 못했습니다. 새로 고침하세요.")
            return result
        finally:
            os.close(fd)
    except BridgeError:
        raise
    except (OSError, ValueError) as error:
        raise BridgeError("association-unavailable", "기본 앱 설정을 안전하게 변경할 수 없습니다. 다시 시도하세요.") from error
    except Exception as error:
        # GLib.Error and other provider failures must not look like success.
        raise BridgeError("association-write", "기본 앱 변경 결과를 확인하지 못했습니다. 새로 고침하세요.") from error


# Profile-local startup selections. Never execute arbitrary commands or scan
# the desktop's own XDG autostart directories (which may have another runner).
STARTUP_ID = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.+-]{0,247}\.desktop\Z")
STARTUP_LIMIT = 20


def startup_context():
    if (os.environ.get("MARSHMALLOW_STANDALONE") != "1"
            or os.environ.get("MARSHMALLOW_STARTUP_APPS") != "1"
            or not managed_session_request("probe")):
        raise BridgeError("startup-unavailable", "자동 시작을 지원하는 관리형 로그인 프로필이 필요합니다.")
    config = Path(os.environ.get("XDG_CONFIG_HOME", ""))
    if not config.is_absolute() or config.resolve() != config:
        raise BridgeError("startup-config", "프로필 설정 경로를 확인할 수 없습니다.")
    info = config.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise BridgeError("startup-config", "개인 프로필 설정 경로가 필요합니다.")
    return config


def startup_api():
    try:
        from gi.repository import Gio
        return Gio
    except (ImportError, ValueError) as error:
        raise BridgeError("startup-unavailable", "자동 시작 앱에는 GIO와 Python GObject가 필요합니다.") from error


def startup_valid_id(key):
    return isinstance(key, str) and STARTUP_ID.fullmatch(key) is not None


def startup_read(config):
    try:
        fd = os.open(config / "marshmallow-startup-apps.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return []
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1 or info.st_mode & 0o077:
            raise BridgeError("startup-config", "자동 시작 목록의 권한을 확인하세요.")
        raw = stream.read(16385)
    if len(raw) > 16384:
        raise BridgeError("startup-config", "자동 시작 목록이 너무 큽니다.")
    ids = json.loads(raw)
    if (not isinstance(ids, list) or len(ids) > STARTUP_LIMIT
            or not all(startup_valid_id(key) for key in ids) or len(set(ids)) != len(ids)):
        raise BridgeError("startup-config", "자동 시작 목록 형식을 확인하세요.")
    return ids


def startup_catalog(api, *, selected=None):
    # Login needs only the saved IDs, but still checks GIO enumeration and
    # the same visibility/executable rules as the settings catalog.
    wanted = None if selected is None else set(selected)
    apps = {}
    if wanted == set():
        return apps
    for app in api.AppInfo.get_all():
        key = app.get_id()
        if not startup_valid_id(key) or (wanted is not None and key not in wanted):
            continue
        if app.should_show() and key not in apps:
            desktop = api.DesktopAppInfo.new(key)
            if desktop is not None and desktop.should_show() and desktop.get_executable():
                apps[key] = desktop
                # Keep searching for missing/ineligible IDs, but once every
                # selected app has passed validation no other row can matter.
                if wanted is not None and len(apps) == len(wanted):
                    break
    return apps


def startup_label(app, key):
    if app is None:
        return key
    name = app.get_display_name() or key
    return "".join(c for c in name if unicodedata.category(c) not in ("Cc", "Cf", "Cs")).strip()[:160] or key


def startup_snapshot(ids, apps):
    # A snapshot uses one sanitized label per app for both sorting and display.
    labels = {key: startup_label(app, key) for key, app in apps.items()}
    selected = set(ids)
    candidates = sorted((key for key in apps if key not in selected),
                        key=lambda key: (labels[key].casefold(), key))
    return {"selected": [{"id": key, "label": labels.get(key, key), "available": key in apps} for key in ids],
            "apps": [{"id": key, "label": labels[key]} for key in candidates[:300]],
            "truncated": len(candidates) > 300}


def startup_save(config, ids):
    # Atomic replacement in the same private profile, retaining unrelated files.
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=config, prefix=".startup-", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(ids, stream, ensure_ascii=True)
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(temporary, config / "marshmallow-startup-apps.json")
        finally:
            temporary.unlink(missing_ok=True)


def startup_request(action, key="", expected=""):
    try:
        config = startup_context()
        api = startup_api()
        if action == "list":
            return startup_snapshot(startup_read(config), startup_catalog(api))
        if action not in ("add", "remove") or not startup_valid_id(key) or len(expected) > 16384:
            raise BridgeError("startup-id", "자동 시작 앱을 다시 선택하세요.")
        # Do not accept edits until the login's launch snapshot has been read.
        # Even a fast edit just after the shell appears applies next login only.
        ready = Path(os.environ["MARSHMALLOW_SESSION_CONTROL"]).parent / "startup-apps.ready"
        if not ready.is_file():
            raise BridgeError("startup-not-ready", "로그인 준비 중입니다. 새로 고침한 뒤 다시 시도하세요.")
        fd = os.open(config / "marshmallow-startup-apps.lock",
                     os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1 or info.st_mode & 0o077:
                raise BridgeError("startup-config", "자동 시작 목록의 잠금을 확인하세요.")
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            ids = startup_read(config)
            if json.loads(expected) != ids:
                raise BridgeError("startup-changed", "자동 시작 목록이 바뀌었습니다. 새로 고침하세요.")
            apps = startup_catalog(api)
            if action == "add":
                if key in ids or key not in apps or len(ids) >= STARTUP_LIMIT:
                    raise BridgeError("startup-id", "앱을 추가할 수 없습니다. 목록을 확인하세요.")
                ids = ids + [key]
            else:
                if key not in ids:
                    raise BridgeError("startup-id", "앱이 목록에 없습니다.")
                ids = [item for item in ids if item != key]
            startup_save(config, ids)
            return startup_snapshot(ids, apps)
        finally:
            os.close(fd)
    except BridgeError:
        raise
    except Exception as error:
        raise BridgeError("startup-error", "자동 시작 목록을 확인하거나 저장하지 못했습니다. 새로 고침하세요.") from error


def startup_run():
    # Supervisor owns a new private runtime directory per login.
    # Claim before launching anything: a shell restart must not replay apps.
    config = startup_context()
    marker = Path(os.environ["MARSHMALLOW_SESSION_CONTROL"]).parent / "startup-apps.started"
    try:
        fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    except FileExistsError:
        return {"alreadyStarted": True, "failed": []}
    os.close(fd)
    ids = startup_read(config)
    # The snapshot above is immutable for this login even if the settings UI
    # saves a different selection while applications are being launched.
    ready = marker.with_name("startup-apps.ready")
    fd = os.open(ready, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    os.close(fd)
    if not ids:
        return {"alreadyStarted": False, "failed": []}
    apps = startup_catalog(startup_api(), selected=ids)
    failed = []
    for index, key in enumerate(ids):
        if not managed_session_request("probe"):
            failed.extend(ids[index:])
            break
        try:
            if key not in apps or not apps[key].launch([], None):
                failed.append(key)
        except Exception:
            failed.append(key)
    return {"alreadyStarted": False, "failed": failed}


def auto_lock_context():
    """Resolve only the currently active, local supervised login."""
    if os.environ.get("MARSHMALLOW_STANDALONE") != "1" or not managed_session_request("probe"):
        raise BridgeError("auto-lock-unavailable", "관리형 로그인 세션에서 자동 잠금을 사용할 수 있습니다.")
    context = local_session()
    if not context:
        raise BridgeError("auto-lock-unavailable", "현재 로그인 세션을 확인하지 못했습니다.")
    owner, path = context
    for key in ("PreparingForSleep", "PreparingForShutdown"):
        if system_bus_scalar(["get-property", owner, LOGIN1_PATH, LOGIN1_MANAGER, key], "b") is not False:
            raise BridgeError("auto-lock-unavailable", "로그인 세션의 전원 상태를 확인하세요.")
    locked = system_bus_scalar(["get-property", owner, path, LOGIN1_SESSION, "LockedHint"], "b")
    if type(locked) is not bool:
        raise BridgeError("auto-lock-unavailable", "화면 잠금 상태를 확인하지 못했습니다.")
    locker = standalone_locker()
    if locker is None:
        raise BridgeError("auto-lock-unavailable", "지원하는 화면 잠금 도구가 필요합니다.")
    return context, locker, locked


def auto_lock_authorized(token, deadline):
    """Recheck the originating shell's live idle observation, exactly once."""
    remaining = deadline - _command_clock()
    if remaining <= 0:
        return False
    try:
        reply = output(["qs", "ipc", "--path", str(SHELL_DIR / "shell.qml"), "call",
                        "marshmallow", "autoLockAuthorized", token], timeout=min(remaining, 1.0))
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    return reply.strip() == "authorized"


def auto_lock_request(apply, token=None):
    if apply and (not isinstance(token, str) or re.fullmatch(r"auto-[a-z0-9-]{1,123}", token) is None):
        raise BridgeError("auto-lock-retired", "유휴 상태가 바뀌어 자동 잠금 요청을 취소했습니다.")
    # An idle observation is time sensitive. Never queue a lock behind a slow
    # service response; lock only when the preflight completed promptly.
    # CLOCK_BOOTTIME includes time spent suspended, unlike monotonic().
    # An idle observation from before suspend cannot authorize a post-resume lock.
    deadline = _command_clock() + 5
    try:
        context, locker, locked = auto_lock_context()
        if not apply:
            return {"available": True}
        # LockedHint is only a reason to suppress another lock; it is not
        # treated as proof of a secure lock or permission to suspend.
        if locked:
            return {"requested": False, "alreadyLocked": True}
        endpoint = Path(os.environ["MARSHMALLOW_SESSION_CONTROL"])
        fd = os.open(endpoint.parent / "auto-lock.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1 or info.st_mode & 0o077:
                raise ValueError("invalid auto-lock guard")
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            observed, selected, locked = auto_lock_context()
            if observed != context or selected != locker:
                raise BridgeError("auto-lock-changed", "로그인 세션 또는 잠금 도구가 바뀌었습니다.")
            if locked:
                return {"requested": False, "alreadyLocked": True}
            # Consume the live idle token only at the backend's final dispatch
            # boundary, after any further service discovery or state checks.
            def authorize_dispatch():
                if _command_clock() >= deadline:
                    raise BridgeError("auto-lock-expired", "자동 잠금 확인 시간이 지났습니다. 다음 유휴 상태에서 다시 확인합니다.")
                authorized = auto_lock_authorized(token, deadline)
                if _command_clock() >= deadline:
                    raise BridgeError("auto-lock-expired", "자동 잠금 확인 시간이 지났습니다. 다음 유휴 상태에서 다시 확인합니다.")
                if not authorized:
                    raise BridgeError("auto-lock-retired", "유휴 상태가 바뀌어 자동 잠금 요청을 취소했습니다.")

            lock_standalone(locker=locker, context=context, before_lock=authorize_dispatch)
            return {"requested": True, "alreadyLocked": False}
        finally:
            os.close(fd)
    except BridgeError:
        raise
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise BridgeError("auto-lock-unavailable", "자동 잠금 요청을 확인하지 못했습니다. 잠금 도구와 세션을 확인하세요.") from error


def settings_modules():
    """Only advertise installed, allowlisted Plasma settings pages."""
    if not shutil.which("systemsettings"):
        return []
    roots = (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    roots = [root for root in roots if os.path.isabs(root)]
    return [mod for mod in SETTINGS_MODULES
            if any(os.path.isfile(os.path.join(root, "applications", mod + ".desktop")) for root in roots)]


def capabilities():
    if os.environ.get("MARSHMALLOW_STANDALONE") == "1":
        kwin = os.environ.get("MARSHMALLOW_COMPOSITOR") == "kwin"
        # Keep Gio on the caller and pin one session context. KWin's
        # locker queries and power permissions are independent read-only
        # probes: neither needs to wait for the other's D-Bus round trips.
        # Reserve one extra worker for the locker while the three startup
        # probes may still be active. Actual actions revalidate as before.
        with ThreadPoolExecutor(max_workers=4 if kwin else 3) as pool:
            managed_read = pool.submit(managed_session_request, "probe")

            def read_session():
                context = local_session()
                if kwin:
                    locker_read = pool.submit(standalone_locker, session_probe=lambda: context)
                else:
                    locker = standalone_locker(session_probe=lambda: context)
                managed = managed_read.result()
                allowed = capability_power_actions(context, include_suspend=managed)
                return managed, locker_read.result() if kwin else locker, allowed

            session_read = pool.submit(read_session)
            pairing_read = pool.submit(pairing_available) if kwin else None
            capture = capture_available()
            managed, locker, allowed = session_read.result()
            pairing = pairing_read.result() if pairing_read is not None else False
        # Actual actions still resolve and validate the session at confirmation.
        session = (["lock"] if locker else []) + (["logout"] if managed else [])
        # The Marshmallow lock (LockRouter.qml) needs the same managed-session
        # suspend permission, without swaylock.
        can_suspend = "suspend" in allowed
        native_suspend = can_suspend and not kwin
        if managed and locker and can_suspend:
            session.append("suspend")
        session.extend(action for action in allowed if action != "suspend")
        return {"shortcuts": [], "homeAction": "", "session": session, "nativeSuspend": native_suspend,
                "capture": capture,
                "modules": [], "pairing": pairing is True, "notifications": False,
                "windowState": False, "pending": ["pairing"] if pairing is None else []}
    # At login this can run before kglobalaccel or KWin's scripting answer on the bus.
    # "pending" lists probes that could not be answered yet, as opposed to a feature
    # that is absent, so the shell can ask again instead of hiding it for the session.
    # These read-only D-Bus calls are independent. Start the potentially slow
    # scripting introspection before querying shortcuts; keep the caller's
    # capture/module probes and all result assembly on the original thread.
    pending = []
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="mallow-plasma-capability") as pool:
        pairing_read = pool.submit(pairing_available)
        try:
            shortcuts = shortcut_names()
        except (OSError, subprocess.SubprocessError):
            shortcuts = []
            pending.append("shortcuts")
        except ValueError:
            shortcuts = []
        # Same XDG rules as settings_modules(): empty means the default, relative entries are ignored.
        roots = (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
        roots = [root for root in roots if os.path.isabs(root)]
        modules = settings_modules()
        notification_module = all((SHELL_DIR / file).is_file() for file in (
            "NotificationAction.qml", "notification-center/NotificationCenter.qml"))
        window_state_module = all((SHELL_DIR / file).is_file() for file in (
            "ClockWindowState.qml", "window-state/ActiveWindowState.qml"))
        home = next((name for name in ("Show Desktop", "Overview") if name in shortcuts), "")
        session = ["lock"] if shutil.which("loginctl") else []
        # All three prompt actions depend on exactly the same service file.
        if any(os.path.isfile(os.path.join(root, "dbus-1/services/org.kde.LogoutPrompt.service")) for root in roots):
            session.extend(("logout", "reboot", "shutdown"))
        capture = capture_available()
        pairing = pairing_read.result()
    if pairing is None:
        pending.append("pairing")
    return {"shortcuts": [name for name in SHORTCUTS if name in shortcuts], "homeAction": home, "session": session,
            "capture": capture,
            "modules": modules, "pairing": pairing is True, "notifications": notification_module,
            "windowState": window_state_module, "pending": pending}


def pairing_available():
    """True or False, or None while KWin's scripting service does not answer yet."""
    files = ("PairingPanel.qml", "pairing/backend/pairctl.py", "pairing/backend/windowpair.js")
    if not (os.environ.get("WAYLAND_DISPLAY") and os.environ.get("DBUS_SESSION_BUS_ADDRESS")
            and all((SHELL_DIR / path).is_file() for path in files)
            and all(importlib.util.find_spec(name) for name in ("dbus", "gi"))):
        return False
    try:
        # Introspection never loads a KWin script or activates a D-Bus service.
        methods = output(["busctl", "--user", "--auto-start=no", "introspect",
                          "org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting"])
        return ".loadScript" in methods and ".unloadScript" in methods
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return None
    except (OSError, subprocess.SubprocessError):
        return False


# These verbs target Plasma services/configuration, not compositor-independent
# capabilities. Reject at the backend boundary as well as in QML: stale UI,
# direct helper calls and a shared user bus must not escape standalone mode.
PLASMA_ONLY_ACTIONS = frozenset({
    "windows", "home", "activate", "close", "settings", "shortcut", "notifier", "dnd",
})


def main(args):
    if os.environ.get("MARSHMALLOW_STANDALONE") == "1" and args and args[0] in PLASMA_ONLY_ACTIONS:
        raise BridgeError("plasma-action-unsupported", "독립 세션에서는 Plasma 전용 동작을 사용할 수 없습니다.")
    if args == ["prepare-notifications"]:
        if os.environ.get("MARSHMALLOW_STANDALONE") == "1":
            return None
        if shell_notifications():
            # Make sure a Plasma widget left from before does not take the service back.
            if notifier() in ("plasma", ""):
                try:
                    switch_notifier("shell", startup=True)
                except (OSError, ValueError, subprocess.SubprocessError):
                    pass
            return None
        helper = SHELL_DIR / "notification-center/open_history.py"
        if helper.is_file() and (SHELL_DIR.parent / "native-notifications/desktop_history.py").is_file():
            subprocess.run([sys.executable, str(helper), "--ensure"], capture_output=True, timeout=15, check=True)
        return None
    if args == ["windows"]:
        return windows()
    if len(args) == 2 and args[0] == "desktop-shortcut":
        return desktop_shortcut(args[1])
    if len(args) == 2 and args[0] == "file-place":
        return file_place(args[1])
    if len(args) == 2 and args[0] == "file-folder":
        return file_folder(args[1])
    if args == ["capabilities"]:
        return capabilities()
    if args == ["time-settings"]:
        return time_settings()
    if len(args) == 4 and args[0] == "time-settings":
        return time_settings(args[1], args[2], args[3])
    if args == ["capture-check"]:
        # The capture panel re-checks after an install without the full, slower probe.
        return {"capture": capture_available()}
    if len(args) == 2 and args[0] == "default-app":
        return default_app_request(args[1])
    if len(args) == 4 and args[0] == "set-default-app":
        return default_app_request(args[1], args[2], args[3])
    if args == ["startup-apps"]:
        return startup_request("list")
    if len(args) == 4 and args[0] == "startup-apps" and args[1] in ("add", "remove"):
        return startup_request(args[1], args[2], args[3])
    if args == ["startup-apps-run"]:
        return startup_run()
    if args == ["network-addresses"]:
        return network_addresses()
    if args == ["network-routing"]:
        return network_routing()
    if args == ["network-connectivity-check"]:
        return network_connectivity_check()
    if args == ["storage"]:
        return home_storage()
    if args == ["storage-breakdown"]:
        return home_storage_breakdown()
    if len(args) == 4 and args[0] == "open-storage-group":
        return open_storage_group(args[1], args[2], args[3])
    if args == ["auto-lock-check"]:
        return auto_lock_request(False)
    if args and args[0] == "auto-lock":
        return auto_lock_request(True, args[1] if len(args) == 2 else None)
    if args == ["external-storage"]:
        return external_storage()
    if args == ["open-trash"]:
        return open_trash()
    if len(args) == 3 and args[0] == "open-external-storage":
        return open_external_storage(args[1], args[2])
    if len(args) == 3 and args[0] == "mount-external-storage":
        return mount_external_storage(args[1], args[2])
    if len(args) == 3 and args[0] == "unmount-external-storage":
        return unmount_external_storage(args[1], args[2])
    if args == ["open-file-manager"]:
        return open_file_manager()
    if args == ["status"]:
        return status()
    if args and args[0] in ("status-live", "glance-live"):
        if os.environ.get("MARSHMALLOW_STANDALONE") != "1" or not args[1:] or any(key not in ("wifi", "bluetooth", "sound") for key in args[1:]):
            raise ValueError("Invalid live device fields")
        if args[0] == "status-live":
            return status(skip=args[1:])
        return {"wifi": None if "wifi" in args[1:] else wifi(), "dnd": dnd()}
    if args in (["sinks"], ["sinks", ""]):
        return sinks()
    if args in (["wifi-list"], ["wifi-list", ""]):
        return {"wifiList": wifi_list()}
    if args == ["wifi-nearby"] or (len(args) == 2 and args[0] == "wifi-join-open"):
        # Import only for these optional commands; bridge helpers are also loaded
        # by tests using a file spec without the shell directory on sys.path.
        import wifi_nearby
        try:
            if args == ["wifi-nearby"]:
                return {"wifiNearby": wifi_nearby.scan(output)}
            selected = json.loads(args[1])
            if not isinstance(selected, dict) or set(selected) != {"bssid", "name"}:
                raise ValueError("Invalid network selection")
            wifi_nearby.join_open(output, selected["bssid"], selected["name"])
        except wifi_nearby.WifiError as error:
            value = None
            if error.code in ("wifi-open-autoconnect", "wifi-open-profile-unconfirmed",
                              "wifi-open-failed", "wifi-open-unconfirmed", "wifi-open-saved"):
                # A manual profile or active connection may now exist; refresh
                # even on failure so the user can choose it without replaying a write.
                current, profiles = wifi_snapshot()
                value = {"wifiList": profiles, **({"wifi": current} if current is not None else {})}
            raise BridgeError(error.code, error.message, value=value) from error
        current, profiles = wifi_snapshot()
        result = {"wifiList": profiles}
        if current is not None:
            result["wifi"] = current
        return result
    if args in (["bt-list"], ["bt-list", ""]):
        return {"btDevices": bt_devices()}
    if args == ["mic"]:
        return {"mic": microphone()}
    if args == ["magnifier"]:
        return magnifier_request()
    if len(args) == 3 and args[0] == "magnifier":
        return magnifier_request(args[1], args[2])
    if args == ["glance"]:
        # What the status chip shows between visits to the control center. Much cheaper than status().
        return {"wifi": wifi(), "dnd": dnd()}
    if args in (["home"], ["home", ""]):
        names = shortcut_names()
        home = next((name for name in ("Show Desktop", "Overview") if name in names), "")
        if not home:
            raise ValueError("Desktop action unavailable")
        return dbus("org.kde.kglobalaccel", "/component/kwin", "org.kde.kglobalaccel.Component", "invokeShortcut", "s", home)
    if len(args) == 2 and args[0] == "activate" and WINDOW_ID.fullmatch(args[1]):
        # Validating with a full window list cost several runner queries per tap.
        if not window_exists(args[1]):
            raise WindowClosedError()
        return dbus("org.kde.KWin", "/WindowsRunner", "org.kde.krunner1", "Run", "ss", args[1], "")
    if len(args) == 2 and args[0] == "close" and WINDOW_ID.fullmatch(args[1]):
        if not window_exists(args[1]):
            raise WindowClosedError()
        # The runner encodes its action in the ID prefix: 0 activates, 1 asks the window to close.
        return dbus("org.kde.KWin", "/WindowsRunner", "org.kde.krunner1", "Run", "ss", "1_" + args[1][2:], "")
    if os.environ.get("MARSHMALLOW_STANDALONE") == "1":
        if args == ["power-actions"]:
            return power_actions()
        if len(args) in (2, 4) and args[0] == "session" and args[1] in ("lock", "suspend"):
            colors = [lock_color(color) for color in args[2:]]
            return (lock_standalone if args[1] == "lock" else lock_and_suspend)(*colors)
        if args == ["session", "suspend-locked"]:
            return suspend_after_native_lock()
        if len(args) == 2 and args[0] == "session" and args[1] in POWER_METHODS:
            method = POWER_METHODS[args[1]]
            context = local_session()
            if not can_power(context, method):
                raise BridgeError("power-unavailable", "현재 로컬 세션에서 전원 제어 권한을 확인하지 못했습니다.")
            output(["busctl", "--system", "--allow-interactive-authorization=no", "--auto-start=no", "call", context[0], LOGIN1_PATH,
                    LOGIN1_MANAGER, method, "b", "false"], timeout=10)
            return None
    if len(args) == 2 and args[0] == "session" and args[1] in SESSION:
        if os.environ.get("MARSHMALLOW_STANDALONE") == "1":
            if args[1] == "logout" and managed_session_request("logout"):
                return None
            else:
                raise BridgeError("session-unsupported", "독립 세션 종료 기능을 사용할 수 없습니다.")
        elif args[1] == "lock":
            lock_session()
        else:
            # KDE shows its own confirmation screen. Nothing ends without the user's answer there.
            output(["busctl", "--user", "call", "org.kde.LogoutPrompt", "/LogoutPrompt",
                    "org.kde.LogoutPrompt", SESSION[args[1]]])
        return None
    if len(args) == 2 and args[0] == "settings" and args[1] in SETTINGS_MODULES:
        # A previously advertised module may have been removed since login.
        if args[1] not in settings_modules():
            raise BridgeError("settings-unavailable", "이 시스템 설정을 사용할 수 없습니다.")
        try:
            subprocess.Popen(["systemsettings", args[1]], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as error:
            raise BridgeError("settings-unavailable", "시스템 설정을 열지 못했습니다.") from error
        return None
    if len(args) == 2 and args[0] == "shortcut" and args[1] in SHORTCUTS:
        # The shell's cached capabilities can become stale during a KWin
        # restart. Recheck the optional workspace actions before invoking.
        if args[1] in WORKSPACE_SHORTCUTS and args[1] not in shortcut_names():
            raise ValueError("Workspace action unavailable")
        return dbus("org.kde.kglobalaccel", "/component/kwin", "org.kde.kglobalaccel.Component", "invokeShortcut", "s", args[1])
    if len(args) == 2 and args[0] == "sound" and args[1] in ("up", "down", "mute"):
        if args[1] == "mute":
            output(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"])
        else:
            output(["wpctl", "set-volume", "-l", "1", "@DEFAULT_AUDIO_SINK@", "5%+" if args[1] == "up" else "5%-"])
        return {"sound": volume()}
    if len(args) == 2 and args[0] == "volume":
        output(["wpctl", "set-volume", "-l", "1", "@DEFAULT_AUDIO_SINK@", f"{percent(args[1]) / 100:.2f}"])
        return {"sound": volume()}
    if len(args) == 2 and args[0] == "brightness":
        # Never go close to dark from a touch slider. The screen has to stay readable.
        level = max(5, percent(args[1]))
        if os.environ.get("MARSHMALLOW_STANDALONE") == "1":
            native = native_backlight()
            if native and shutil.which("busctl"):
                return set_native_brightness(level, native)
        device = backlight_device()
        output(["brightnessctl", "-q", *device_args(device), "set", f"{level}%"])
        return {"brightness": read_brightness(device)}
    if len(args) == 2 and args[0] == "wifi" and args[1] in ("on", "off"):
        return set_wifi(args[1])
    if len(args) == 2 and args[0] == "wifi-connect":
        return connect_wifi(args[1])
    if len(args) == 2 and args[0] == "wifi-disconnect":
        return disconnect_wifi(args[1])
    if len(args) == 2 and args[0] in ("bt-connect", "bt-disconnect"):
        return change_bt_connection(args[0].removeprefix("bt-"), args[1])
    if len(args) == 2 and args[0] == "set-sink" and re.fullmatch(r"[1-9][0-9]{0,9}", args[1]):
        if int(args[1]) not in {sink["id"] for sink in sinks()["sinks"]}:
            raise BridgeError("sink-unavailable", "선택한 오디오 출력을 찾을 수 없습니다.")
        output(["wpctl", "set-default", args[1]])
        return sinks()
    if len(args) == 2 and args[0] == "mic-volume":
        level = percent(args[1])
        try:
            output(["wpctl", "set-volume", "-l", "1", "@DEFAULT_AUDIO_SOURCE@", f"{level / 100:.2f}"])
        except (OSError, subprocess.SubprocessError) as error:
            raise BridgeError("mic-volume-unavailable", "마이크 음량을 바꾸지 못했습니다. 연결을 확인하세요.",
                              value={"mic": microphone()}) from error
        state = microphone()
        if not state["available"] or abs(state["value"] - level) > 1:
            raise BridgeError("mic-volume-unconfirmed", "마이크 음량을 확인하지 못했습니다. 다시 시도하세요.",
                              value={"mic": state})
        return {"mic": state}
    if len(args) == 2 and args[0] == "mic" and args[1] in ("mute", "unmute", "toggle"):
        mute = {"mute": "1", "unmute": "0", "toggle": "toggle"}
        output(["wpctl", "set-mute", "@DEFAULT_AUDIO_SOURCE@", mute[args[1]]])
        return {"mic": microphone()}
    if len(args) == 2 and args[0] == "notifier" and args[1] in ("shell", "plasma"):
        switch_notifier(args[1])
        return {"notifier": notifier()}
    if len(args) == 2 and args[0] == "dnd" and args[1] in ("on", "off"):
        if args[1] == "on":
            # Plasma's own "until turned off" also stores a date one year ahead.
            later = datetime.now() + timedelta(days=365)
            until = f"{later.year},{later.month},{later.day},{later.hour},{later.minute},{later.second}"
            output(["kwriteconfig6", *DND, "--notify", until])
        else:
            output(["kwriteconfig6", *DND, "--notify", "--delete"])
        return {"dnd": dnd()}
    if len(args) == 2 and args[0] == "bluetooth" and args[1] in ("on", "off"):
        output(["bluetoothctl", "power", args[1]])
        # Several bluez versions exit 0 after "Failed to set power on: org.bluez.Error.Blocked".
        state = bluetooth()
        if state is None:
            raise BridgeError("bluetooth-unavailable", "블루투스 어댑터를 찾을 수 없습니다.")
        if state["enabled"] != (args[1] == "on"):
            raise BridgeError("bluetooth-blocked", "블루투스를 켜지 못했습니다. 비행기 모드나 무선 차단 스위치를 확인하세요."
                              if args[1] == "on" else "블루투스를 끄지 못했습니다. 잠시 후 다시 시도하세요.")
        return {"bluetooth": state}
    raise ValueError("Unknown action")


if __name__ == "__main__":
    try:
        print(json.dumps({"ok": True, "value": main(sys.argv[1:])}, ensure_ascii=False))
    except BridgeError as err:
        reply = {"ok": False, "error": err.code, "message": err.message}
        if err.value is not None:
            reply["value"] = err.value
        print(json.dumps(reply, ensure_ascii=False))
        sys.exit(1)
    except (ValueError, IndexError, KeyError, OSError, subprocess.SubprocessError) as err:
        print(json.dumps({"ok": False, "error": type(err).__name__}))
        sys.exit(1)
    except Exception:  # noqa: BLE001 - the shell must always receive one JSON reply
        print(json.dumps({"ok": False, "error": "internal"}))
        sys.exit(1)
