#!/usr/bin/env python3
"""Read KDE session data. All state-changing commands originate from a UI gesture."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import gettext
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


UUID = r"[\da-fA-F]{8}-[\da-fA-F]{4}-[\da-fA-F]{4}-[\da-fA-F]{4}-[\da-fA-F]{12}"
WINDOW_ID = re.compile(rf"0_(?:\{{{UUID}\}}|{UUID})")
SHORTCUTS = ("Overview", "Grid View", "Edit Tiles")
SHELL_DIR = Path(__file__).resolve().parent
SESSION = {"lock": "", "logout": "promptLogout", "reboot": "promptReboot", "shutdown": "promptShutDown"}


class BridgeError(ValueError):
    """A failure the shell can explain: a stable code plus a user-facing message."""
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


class WindowClosedError(BridgeError):
    def __init__(self):
        super().__init__("window-closed", "선택한 창이 닫혔습니다. 다른 창을 고르세요.")


def output(args):
    # Device CLIs translate status words in the desktop locale. Their output is
    # a protocol here; retain UTF-8 for SSIDs/window titles, but stable C labels.
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env={**os.environ, "LC_ALL": "C"}, timeout=4, check=True).stdout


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
            for row in result:
                if not row["icon"]:
                    row["appId"] = window_app_id(row["id"])
            return sorted(result, key=lambda item: item["title"].casefold())
    return []


def volume():
    if not shutil.which("wpctl"):
        return None
    try:
        status = output(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"])
        amount = re.search(r"Volume:\s*([0-9.]+)", status)
        return {"value": round(float(amount[1]) * 100), "muted": "[MUTED]" in status} if amount else None
    except (OSError, ValueError, OverflowError, subprocess.SubprocessError):
        return None


def quiet(args):
    try:
        return output(args)
    except (OSError, subprocess.SubprocessError):
        return ""


def brightness():
    if not shutil.which("brightnessctl"):
        return None
    # Machine-readable form: device,class,current,percent%,max
    fields = quiet(["brightnessctl", "-m"]).strip().split(",")
    if len(fields) < 5 or fields[1] != "backlight" or not fields[3].endswith("%"):
        return None
    try:
        return max(0, min(100, int(fields[3][:-1])))
    except ValueError:
        return None


def wifi():
    if not shutil.which("nmcli"):
        return None
    radio = quiet(["nmcli", "-t", "-f", "WIFI", "radio"]).strip()
    if radio not in ("enabled", "disabled"):
        return None
    name = ""
    for line in quiet(["nmcli", "-t", "-f", "TYPE,STATE,CONNECTION", "device"]).splitlines():
        kind, _, rest = line.partition(":")
        state, _, connection = rest.partition(":")
        if kind == "wifi" and state == "connected":
            name = re.sub(r"\\([\\:])", r"\1", connection)
            break
    return {"enabled": radio == "enabled", "name": name}


def bluetooth():
    if not shutil.which("bluetoothctl"):
        return None
    powered = re.search(r"^\s*Powered:\s*(yes|no)\s*$", quiet(["bluetoothctl", "show"]), re.MULTILINE)
    return {"enabled": powered[1] == "yes"} if powered else None


DND = ["--file", "plasmanotifyrc", "--group", "DoNotDisturb", "--key", "Until"]


def dnd():
    # Plasma keeps "do not disturb until" in its notification settings and watches the file.
    if not (shutil.which("kreadconfig6") and shutil.which("kwriteconfig6")):
        return None
    until = quiet(["kreadconfig6", *DND]).strip()
    try:
        # KConfig writes a date as "year,month,day,hour,minute,second".
        if "," in until:
            parts = [int(float(part)) for part in until.split(",")]
            moment = datetime(*parts[:6])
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
# The shell adds such a widget to a panel-free desktop, so handing over means removing those.
DROP_PLASMA_WIDGETS = """
var removed = 0;
desktops().forEach(function (desktop) {
    desktop.widgets("org.kde.plasma.notifications").forEach(function (widget) { widget.remove(); removed += 1; });
});
print(removed + " " + panels().length);
"""


def dropped_widgets(reply):
    """(removed, panels) from the script's printed line, or (None, None) when unreadable."""
    counts = re.search(r"(\d+) (\d+)", reply or "")
    return (int(counts[1]), int(counts[2])) if counts else (None, None)


def switch_notifier(target, *, startup=False):
    if target == "plasma":
        helper = SHELL_DIR / "notification-center/open_history.py"
        if not helper.is_file():
            raise ValueError("Notification helper unavailable")
        subprocess.run([sys.executable, str(helper), "--ensure"], capture_output=True, timeout=15, check=True)
        return
    if notifier() != "plasma":
        return
    removed, panels = dropped_widgets(output([
        "busctl", "--user", "--auto-start=no", "call", "org.kde.plasmashell", "/PlasmaShell",
        "org.kde.PlasmaShell", "evaluateScript", "s", DROP_PLASMA_WIDGETS]))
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


def shell_notifications():
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "marshmallow-touch.json"
    try:
        return json.loads(config.read_text(encoding="utf-8")).get("shellNotifications") is True
    except (OSError, ValueError, AttributeError):
        return False


def status():
    # Each probe is a separate CLI with its own 4 s limit. bluetoothctl waits
    # for a missing bluetoothd and nmcli for a stopped NetworkManager, so run
    # them side by side: one slow tool no longer stalls the others in turn.
    probes = {"sound": volume, "brightness": brightness, "wifi": wifi, "bluetooth": bluetooth,
              "dnd": dnd, "notifier": notifier}
    with ThreadPoolExecutor(max_workers=len(probes)) as pool:
        futures = {key: pool.submit(probe) for key, probe in probes.items()}
        return {key: future.result() for key, future in futures.items()}


def capture():
    if not shutil.which("spectacle"):
        raise ValueError("Capture tool unavailable")
    pictures = quiet(["xdg-user-dir", "PICTURES"]).strip() if shutil.which("xdg-user-dir") else ""
    folder = Path(pictures if pictures and Path(pictures).is_absolute() else Path.home() / "Pictures") / "Screenshots"
    folder.mkdir(parents=True, exist_ok=True)
    # Reserve a private, unique file before invoking Spectacle. Two quick taps
    # must not replace a previous capture or follow a predictable target symlink.
    fd, name = tempfile.mkstemp(prefix=datetime.now().strftime("marshmallow-%Y%m%d-%H%M%S-"),
                                suffix=".png", dir=folder)
    os.close(fd)
    target = Path(name)
    try:
        subprocess.run(["spectacle", "--background", "--nonotify", "--fullscreen", "--output", str(target)],
                       capture_output=True, timeout=20, check=True)
        if target.is_symlink() or not target.is_file() or target.stat().st_size == 0:
            raise ValueError("Capture failed")
        return {"file": target.name}
    except BaseException:
        target.unlink(missing_ok=True)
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


def capabilities():
    # At login this can run before kglobalaccel or KWin's scripting answer on the bus.
    # "pending" lists probes that could not be answered yet, as opposed to a feature
    # that is absent, so the shell can ask again instead of hiding it for the session.
    pending = []
    try:
        shortcuts = shortcut_names()
    except (OSError, subprocess.SubprocessError):
        shortcuts = []
        pending.append("shortcuts")
    except ValueError:
        shortcuts = []
    roots = os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":")
    modules = [mod for mod in ("kcm_kscreen", "kcm_pulseaudio", "kcm_networkmanagement", "kcm_bluetooth")
               if shutil.which("systemsettings") and any(os.path.isfile(os.path.join(root, "applications", mod + ".desktop")) for root in roots)]
    notification_module = all((SHELL_DIR / file).is_file() for file in (
        "NotificationAction.qml", "notification-center/NotificationCenter.qml"))
    window_state_module = all((SHELL_DIR / file).is_file() for file in (
        "ClockWindowState.qml", "window-state/ActiveWindowState.qml"))
    home = next((name for name in ("Show Desktop", "Overview") if name in shortcuts), "")
    session = [name for name, ready in (
        ("lock", bool(shutil.which("loginctl"))),
        *((name, any(os.path.isfile(os.path.join(root, "dbus-1/services/org.kde.LogoutPrompt.service")) for root in roots))
          for name in ("logout", "reboot", "shutdown"))) if ready]
    pairing = pairing_available()
    if pairing is None:
        pending.append("pairing")
    return {"shortcuts": [name for name in SHORTCUTS if name in shortcuts], "homeAction": home, "session": session,
            "capture": bool(shutil.which("spectacle")),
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


def main(args):
    if args == ["prepare-notifications"]:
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
    if args == ["capabilities"]:
        return capabilities()
    if args == ["status"]:
        return status()
    if args == ["glance"]:
        # What the status chip shows between visits to the control center. Much cheaper than status().
        return {"wifi": wifi(), "dnd": dnd()}
    if args == ["home", ""]:
        names = shortcut_names()
        home = next((name for name in ("Show Desktop", "Overview") if name in names), "")
        if not home:
            raise ValueError("Desktop action unavailable")
        return dbus("org.kde.kglobalaccel", "/component/kwin", "org.kde.kglobalaccel.Component", "invokeShortcut", "s", home)
    if len(args) == 2 and args[0] == "activate" and WINDOW_ID.fullmatch(args[1]):
        if not any(window["id"] == args[1] for window in windows()):
            raise WindowClosedError()
        return dbus("org.kde.KWin", "/WindowsRunner", "org.kde.krunner1", "Run", "ss", args[1], "")
    if len(args) == 2 and args[0] == "close" and WINDOW_ID.fullmatch(args[1]):
        if not any(window["id"] == args[1] for window in windows()):
            raise WindowClosedError()
        # The runner encodes its action in the ID prefix: 0 activates, 1 asks the window to close.
        return dbus("org.kde.KWin", "/WindowsRunner", "org.kde.krunner1", "Run", "ss", "1_" + args[1][2:], "")
    if len(args) == 2 and args[0] == "session" and args[1] in SESSION:
        if args[1] == "lock":
            output(["loginctl", "lock-session"])
        else:
            # KDE shows its own confirmation screen. Nothing ends without the user's answer there.
            output(["busctl", "--user", "call", "org.kde.LogoutPrompt", "/LogoutPrompt",
                    "org.kde.LogoutPrompt", SESSION[args[1]]])
        return None
    if len(args) == 2 and args[0] == "shortcut" and args[1] in SHORTCUTS:
        return dbus("org.kde.kglobalaccel", "/component/kwin", "org.kde.kglobalaccel.Component", "invokeShortcut", "s", args[1])
    if len(args) == 2 and args[0] == "sound" and args[1] in ("up", "down", "mute"):
        if args[1] == "mute":
            output(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"])
        else:
            output(["wpctl", "set-volume", "-l", "1", "@DEFAULT_AUDIO_SINK@", "5%+" if args[1] == "up" else "5%-"])
        return status()
    if len(args) == 2 and args[0] == "volume":
        output(["wpctl", "set-volume", "-l", "1", "@DEFAULT_AUDIO_SINK@", f"{percent(args[1]) / 100:.2f}"])
        return status()
    if len(args) == 2 and args[0] == "brightness":
        # Never go close to dark from a touch slider. The screen has to stay readable.
        output(["brightnessctl", "-q", "set", f"{max(5, percent(args[1]))}%"])
        return status()
    if len(args) == 2 and args[0] == "wifi" and args[1] in ("on", "off"):
        output(["nmcli", "radio", "wifi", args[1]])
        return status()
    if args in (["capture"], ["capture", ""]):
        return capture()
    if len(args) == 2 and args[0] == "notifier" and args[1] in ("shell", "plasma"):
        switch_notifier(args[1])
        return status()
    if len(args) == 2 and args[0] == "dnd" and args[1] in ("on", "off"):
        if args[1] == "on":
            # Plasma's own "until turned off" also stores a date one year ahead.
            later = datetime.now() + timedelta(days=365)
            until = f"{later.year},{later.month},{later.day},{later.hour},{later.minute},{later.second}"
            output(["kwriteconfig6", *DND, "--notify", until])
        else:
            output(["kwriteconfig6", *DND, "--notify", "--delete"])
        return status()
    if len(args) == 2 and args[0] == "bluetooth" and args[1] in ("on", "off"):
        output(["bluetoothctl", "power", args[1]])
        return status()
    raise ValueError("Unknown action")


if __name__ == "__main__":
    try:
        print(json.dumps({"ok": True, "value": main(sys.argv[1:])}, ensure_ascii=False))
    except BridgeError as err:
        print(json.dumps({"ok": False, "error": err.code, "message": err.message}, ensure_ascii=False))
        sys.exit(1)
    except (ValueError, IndexError, KeyError, OSError, subprocess.SubprocessError) as err:
        print(json.dumps({"ok": False, "error": type(err).__name__}))
        sys.exit(1)
    except Exception:  # noqa: BLE001 - the shell must always receive one JSON reply
        print(json.dumps({"ok": False, "error": "internal"}))
        sys.exit(1)
