#!/usr/bin/env python3
"""Read KDE session data. All state-changing commands originate from a UI gesture."""
import gettext
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


UUID = r"[\da-fA-F]{8}-[\da-fA-F]{4}-[\da-fA-F]{4}-[\da-fA-F]{4}-[\da-fA-F]{12}"
WINDOW_ID = re.compile(rf"0_(?:\{{{UUID}\}}|{UUID})")
SHORTCUTS = ("Overview", "Grid View", "Edit Tiles")
SHELL_DIR = Path(__file__).resolve().parent


class WindowClosedError(ValueError):
    pass


def output(args):
    return subprocess.run(args, capture_output=True, text=True, timeout=4, check=True).stdout


def dbus(service, path, interface, method, *args):
    reply = output(["busctl", "--user", "--auto-start=no", "--json=short", "call",
                    service, path, interface, method, *args])
    return json.loads(reply)["data"][0] if reply.strip() else None


def window_app_id(window_id):
    # GTK and Chromium windows can omit the runner's icon even though KWin
    # knows the corresponding desktop file. Use the UUID, never the caption.
    try:
        fields = dbus("org.kde.KWin", "/KWin", "org.kde.KWin", "getWindowInfo",
                      "s", window_id.removeprefix("0_"))
    except (OSError, ValueError, subprocess.SubprocessError):
        return ""
    for key in ("desktopFile", "resourceClass", "resourceName"):
        field = (fields or {}).get(key, {})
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
        result = [{"id": row[0], "title": row[1], "icon": row[2]} for row in matches
                  if WINDOW_ID.fullmatch(row[0]) and (row[1].strip() or row[2].strip())]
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
    except (OSError, subprocess.SubprocessError):
        return None


def capabilities():
    try:
        shortcuts = dbus("org.kde.kglobalaccel", "/component/kwin", "org.kde.kglobalaccel.Component", "shortcutNames")
    except (OSError, subprocess.SubprocessError):
        shortcuts = []
    roots = os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":")
    modules = [mod for mod in ("kcm_kscreen", "kcm_pulseaudio", "kcm_networkmanagement", "kcm_bluetooth")
               if shutil.which("systemsettings") and any(os.path.isfile(os.path.join(root, "applications", mod + ".desktop")) for root in roots)]
    notification_module = all((SHELL_DIR / file).is_file() for file in (
        "NotificationAction.qml", "notification-center/NotificationCenter.qml"))
    window_state_module = all((SHELL_DIR / file).is_file() for file in (
        "ClockWindowState.qml", "window-state/ActiveWindowState.qml"))
    home = next((name for name in ("Show Desktop", "Overview") if name in shortcuts), "")
    return {"shortcuts": [name for name in SHORTCUTS if name in shortcuts], "homeAction": home,
            "modules": modules, "pairing": pairing_available(), "notifications": notification_module,
            "windowState": window_state_module}


def pairing_available():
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
    except (OSError, subprocess.SubprocessError):
        return False


def main(args):
    if args == ["prepare-notifications"]:
        helper = SHELL_DIR / "notification-center/open_history.py"
        if helper.is_file() and (SHELL_DIR.parent / "native-notifications/desktop_history.py").is_file():
            subprocess.run([sys.executable, str(helper), "--ensure"], capture_output=True, timeout=15, check=True)
        return None
    if args == ["windows"]:
        return windows()
    if args == ["capabilities"]:
        return capabilities()
    if args == ["volume"]:
        return volume()
    if args == ["home", ""]:
        names = dbus("org.kde.kglobalaccel", "/component/kwin", "org.kde.kglobalaccel.Component", "shortcutNames")
        home = next((name for name in ("Show Desktop", "Overview") if name in names), "")
        if not home:
            raise ValueError("Desktop action unavailable")
        return dbus("org.kde.kglobalaccel", "/component/kwin", "org.kde.kglobalaccel.Component", "invokeShortcut", "s", home)
    if len(args) == 2 and args[0] == "activate" and WINDOW_ID.fullmatch(args[1]):
        if not any(window["id"] == args[1] for window in windows()):
            raise WindowClosedError()
        return dbus("org.kde.KWin", "/WindowsRunner", "org.kde.krunner1", "Run", "ss", args[1], "")
    if len(args) == 2 and args[0] == "shortcut" and args[1] in SHORTCUTS:
        return dbus("org.kde.kglobalaccel", "/component/kwin", "org.kde.kglobalaccel.Component", "invokeShortcut", "s", args[1])
    if len(args) == 2 and args[0] == "sound" and args[1] in ("up", "down", "mute"):
        if args[1] == "mute":
            output(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"])
        else:
            output(["wpctl", "set-volume", "-l", "1", "@DEFAULT_AUDIO_SINK@", "5%+" if args[1] == "up" else "5%-"])
        return volume()
    raise ValueError("Unknown action")


if __name__ == "__main__":
    try:
        print(json.dumps({"ok": True, "value": main(sys.argv[1:])}, ensure_ascii=False))
    except WindowClosedError:
        print(json.dumps({"ok": False, "error": "window-closed",
                          "message": "선택한 창이 닫혔습니다. 다른 창을 고르세요."}, ensure_ascii=False))
        sys.exit(1)
    except (ValueError, IndexError, KeyError, OSError, subprocess.SubprocessError) as err:
        print(json.dumps({"ok": False, "error": type(err).__name__}))
        sys.exit(1)
