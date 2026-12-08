#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Open the existing Plasma notification widget without accessing its history."""
import configparser
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time

APPLET = "org.kde.plasma.notifications"
PLASMA = "org.kde.plasmashell"
ACCEL = "org.kde.kglobalaccel"
COMPONENT = "org.kde.kglobalaccel.Component"


def xdg_home(name, default):
    """The XDG spec and Qt ignore a relative value; read the same files Plasma does."""
    value = os.environ.get(name)
    return Path(value) if value and Path(value).is_absolute() else Path.home() / default


def notification_widget_ids():
    config_home = xdg_home("XDG_CONFIG_HOME", ".config")
    config = configparser.RawConfigParser(interpolation=None, strict=False)
    try:
        config.read(config_home / "plasma-org.kde.plasma.desktop-appletsrc", encoding="utf-8")
    except (OSError, UnicodeError, configparser.Error):
        return []
    ids = []
    for section in config.sections():
        match = re.fullmatch(r"Containments\]\[\d+(?:\]\[Applets\]\[\d+)*\]\[Applets\]\[(\d+)", section)
        if match and config.get(section, "plugin", fallback="") == APPLET:
            ids.append(match[1])
    return ids


class ActivationUncertain(RuntimeError):
    """An activation may already have happened; do not try another toggle."""


class ServiceChanged(RuntimeError):
    pass


def require_owner(bus, expected):
    import dbus
    try:
        if (bus.get_name_owner(PLASMA) == expected
                and bus.get_name_owner("org.freedesktop.Notifications") == expected):
            return
    except dbus.DBusException:
        pass
    raise ServiceChanged("notification service changed")


def shortcut(bus, plasma_owner=None):
    import dbus
    try:
        if plasma_owner is None:
            plasma_owner = bus.get_name_owner(PLASMA)
        accel_owner = bus.get_name_owner(ACCEL)
        instance = bus.get_object(accel_owner, "/component/plasmashell", introspect=False)
        names = instance.get_dbus_method("shortcutNames", COMPONENT)(timeout=1.5)
        if not isinstance(names, (list, tuple)):
            return False
        names = {name for name in names if isinstance(name, str)}
        for name in ["show notification history", "Show Notification History",
                     *("activate widget " + str(i) for i in notification_widget_ids())]:
            if name in names:
                require_owner(bus, plasma_owner)
                if bus.get_name_owner(ACCEL) != accel_owner:
                    return False
                invoke = instance.get_dbus_method("invokeShortcut", COMPONENT)
                try:
                    invoke(name, signature="s", timeout=1.5)
                except dbus.DBusException as error:
                    raise ActivationUncertain("notification activation uncertain") from error
                return True
    except dbus.DBusException:
        # Discovery failed before dispatch; accessibility fallback is safe.
        pass
    return False


def applet_labels():
    # A panel's locale can differ from the launcher's. Use the localized names
    # of this exact plugin as installed by Plasma. No translated button guessing.
    labels = {"Notifications"}
    data_home = xdg_home("XDG_DATA_HOME", ".local/share")
    roots = [data_home, *(Path(root) for root in
             (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if root)]
    for root in dict.fromkeys(root for root in roots if root.is_absolute()):
        item = root / "plasma/plasmoids" / APPLET / "metadata.json"
        try:
            names = names_from_metadata(item.read_text(encoding="utf-8"))
        except (OSError, UnicodeError):
            continue
        if names:
            return labels | names
    for tool in [shutil.which("qtplugininfo6"), "/usr/lib/qt6/bin/qtplugininfo", "/usr/lib64/qt6/bin/qtplugininfo"]:
        if not tool or not os.access(tool, os.X_OK):
            continue
        libs = [Path("/usr/lib/qt6/plugins"), *Path("/usr/lib").glob("*-linux-gnu/qt6/plugins"),
                Path("/usr/lib64/qt6/plugins")]
        for folder in libs:
            module = folder / "plasma/applets" / (APPLET + ".so")
            if module.is_file():
                try:
                    result = subprocess.run([tool, "--full-json", str(module)], text=True,
                                            encoding="utf-8", errors="replace", capture_output=True, timeout=1.5)
                except (OSError, subprocess.SubprocessError):
                    continue
                if result.returncode == 0:
                    names = names_from_metadata(result.stdout)
                    if names:
                        return labels | names
    return labels


def names_from_metadata(source):
    try:
        metadata = json.loads(source)
    except (TypeError, ValueError):
        return set()
    if not isinstance(metadata, dict):
        return set()
    metadata = metadata.get("MetaData", metadata)
    if not isinstance(metadata, dict):
        return set()
    plugin = metadata.get("KPlugin", {})
    if not isinstance(plugin, dict):
        return set()
    return {value for key, value in plugin.items()
            if (key == "Name" or key.startswith("Name[")) and isinstance(value, str) and value}


def press_notification_button(Atspi, application, labels, before_press=lambda: None):
    from gi.repository import GLib
    # Qt exposes the visible tray and its hidden-items grid as separate windows.
    # Read names only on native tray button controls. Notification rows and
    # the full popup representation are outside the traversal.
    windows = [application.get_child_at_index(i) for i in range(application.get_child_count())]
    for frame_id in ("QApplication.PanelView", "QApplication.popupWindow"):
        for window in windows:
            if not window or window.get_accessible_id() != frame_id:
                continue
            stack = [(window, 0)]
            scanned = 0
            while stack and scanned < 256:
                item, depth = stack.pop()
                if not item or depth > 6:
                    continue
                scanned += 1
                try:
                    identity = item.get_accessible_id() or ""
                    hidden_grid = ".HiddenItemsView_" in identity
                    if depth and frame_id.endswith(".popupWindow") and not hidden_grid:
                        continue
                    native_button = identity.rsplit(".", 1)[-1]
                    if item.get_role() == Atspi.Role.BUTTON and (
                            native_button.startswith("QQuickFocusScope") or native_button == "expandApplet"):
                        if item.get_name() in labels:
                            action = item.get_action_iface()
                            if action:
                                for i in range(action.get_n_actions()):
                                    if action.get_action_name(i).casefold() != "press":
                                        continue
                                    before_press()
                                    try:
                                        pressed = action.do_action(i)
                                    except GLib.Error as error:
                                        raise ActivationUncertain("notification activation uncertain") from error
                                    if not pressed:
                                        raise ActivationUncertain("notification activation uncertain")
                                    return True
                    stack.extend((item.get_child_at_index(i), depth + 1)
                                 for i in reversed(range(item.get_child_count())))
                except GLib.Error:
                    # Tray items can move between the visible and hidden grids.
                    continue
    return False


def open_existing(prepare=False):
    import dbus
    bus = dbus.SessionBus()
    try:
        owner = bus.get_name_owner(PLASMA)
        helper = Path(__file__).resolve().parents[2] / "native-notifications" / "desktop_history.py"
        if helper.is_file():
            shell = bus.get_object(owner, "/PlasmaShell", introspect=False)
            try:
                count = shell.get_dbus_method("evaluateScript", "org.kde.PlasmaShell")("print(panels().length)", timeout=2)
            except dbus.DBusException:
                count = None
            if str(count).strip() == "0":
                command = [sys.executable, str(helper)] + (["--ensure"] if prepare else [])
                result = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=9)
                # Match NotificationCenter.qml's service/widget/communication
                # messages instead of blaming every failure on a missing widget.
                return result.returncode if result.returncode in (0, 1, 2, 3) else 1
        if prepare:
            return 0
        if owner != bus.get_name_owner("org.freedesktop.Notifications"):
            return 2
    except dbus.DBusException:
        return 2
    try:
        if shortcut(bus, owner):
            return 0
        return open_accessible(bus, owner)
    except ActivationUncertain:
        return 1
    except ServiceChanged:
        return 2


def open_accessible(bus, owner):
    import gi
    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi
    from gi.repository import GLib
    Atspi.set_timeout(500, 900)
    daemon = bus.get_object("org.freedesktop.DBus", "/org/freedesktop/DBus", introspect=False)
    pid = daemon.get_dbus_method("GetConnectionUnixProcessID", "org.freedesktop.DBus")(owner, timeout=1)
    labels = applet_labels()
    desktop = Atspi.get_desktop(0)
    deadline = time.monotonic() + 2.5
    while time.monotonic() < deadline:
        for i in range(desktop.get_child_count()):
            app = desktop.get_child_at_index(i)
            try:
                if app and app.get_process_id() == pid and press_notification_button(
                        Atspi, app, labels, lambda: require_owner(bus, owner)):
                    return 0
            except GLib.Error:
                continue
        time.sleep(.12)
    return 3


if __name__ == "__main__":
    signal.alarm(14)
    try:
        if sys.argv[1:] not in ([], ["--ensure"]):
            sys.exit(1)
        sys.exit(open_existing(prepare=sys.argv[1:] == ["--ensure"]))
    except Exception:
        # Send a localized message from the UI, without logging any bus payload.
        sys.exit(1)
