#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Prepare or toggle the standard Plasma notifications widget on a panel-free desktop."""

import argparse
import json
import sys
import time

import dbus


PLASMA = "org.kde.plasmashell"
NOTIFICATIONS = "org.freedesktop.Notifications"
ACCEL = "org.kde.kglobalaccel"
COMPONENT = ACCEL + ".Component"
NO_OWNER = "org.freedesktop.DBus.Error.NameHasNoOwner"

# evaluateScript runs sequentially in plasmashell. Recheck the layout and reuse
# the widget there so simultaneous starts cannot create two desktop widgets.
PREPARE_WIDGET = """
(function (inTransition) {
    if (!inTransition && panels().length > 0) {
        print(JSON.stringify({status: "panels"}));
        return;
    }
    const primary = desktopForScreen(0);
    if (!primary) {
        print(JSON.stringify({status: "desktop"}));
        return;
    }
    const plugin = "org.kde.plasma.notifications";
    let widget = primary.widgets(plugin)[0];
    let created = false;
    if (!widget) {
        const others = desktopsForActivity(currentActivity());
        for (const desktop of others) {
            if (desktop.screen >= 0 && desktop.id !== primary.id) {
                widget = desktop.widgets(plugin)[0];
                if (widget) break;
            }
        }
    }
    if (!widget) {
        if (primary.locked) {
            print(JSON.stringify({status: "locked"}));
            return;
        }
        const size = 96;
        const x = Math.max(0, screenGeometry(0).width - size - 16);
        // Leave the shell's top-right clock and its touch area clear.
        widget = primary.addWidget(plugin, x, 80, size, size);
        created = true;
    }
    if (!widget || widget.type !== plugin) {
        print(JSON.stringify({status: "widget"}));
        return;
    }
    if (created) {
        // Only widgets we create may be removed during a later handoff.
        // Reused desktop widgets and their settings still belong to the user.
        const group = widget.currentConfigGroup;
        widget.currentConfigGroup = ["Marshmallow"];
        widget.writeConfig("createdBy", "org.marshmallow");
        widget.currentConfigGroup = group;
    }
    // Plasma registers "activate widget <id>" even with an empty key sequence.
    // An assigned shortcut already owns the same action.
    if (!widget.globalShortcut) widget.globalShortcut = "";
    print(JSON.stringify({status: "ready", id: widget.id}));
})(ALLOW_PANELS)
"""


class Unavailable(Exception):
    pass


class ServiceUnavailable(Unavailable):
    pass


def owner(bus, name):
    try:
        return str(bus.get_name_owner(name))
    except dbus.DBusException as error:
        if error.get_dbus_name() == NO_OWNER:
            return None
        raise


def prepare_or_open(bus, *, prepare_only=False, in_transition=False):
    shell_owner = owner(bus, PLASMA)
    if not shell_owner or owner(bus, NOTIFICATIONS) not in (None, shell_owner):
        raise ServiceUnavailable("기본 Plasma 알림 서비스를 사용할 수 없습니다.")
    shell = bus.get_object(shell_owner, "/PlasmaShell", introspect=False)
    evaluate = shell.get_dbus_method("evaluateScript", "org.kde.PlasmaShell")
    script = PREPARE_WIDGET.replace("ALLOW_PANELS", "true" if in_transition else "false")
    try:
        result = json.loads(str(evaluate(script, signature="s", timeout=4)))
    except (TypeError, ValueError):
        raise Unavailable("현재 바탕 화면에서 알림 위젯을 준비할 수 없습니다.") from None
    if not isinstance(result, dict):
        raise Unavailable("현재 바탕 화면에서 알림 위젯을 준비할 수 없습니다.")
    if result.get("status") == "panels":
        raise Unavailable("패널이 있는 세션에서는 기존 알림 위젯을 이용하세요.")
    if result.get("status") == "locked":
        raise Unavailable("잠긴 바탕 화면에는 알림 위젯을 추가할 수 없습니다.")
    if result.get("status") != "ready" or type(result.get("id")) is not int or result["id"] <= 0:
        raise Unavailable("현재 바탕 화면에서 알림 위젯을 준비할 수 없습니다.")

    widget_id = result["id"]
    action = f"activate widget {widget_id}"
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        current_owner = owner(bus, NOTIFICATIONS)
        if owner(bus, PLASMA) != shell_owner or current_owner not in (None, shell_owner):
            raise ServiceUnavailable("Plasma 알림 서비스가 변경되어 다시 시도해야 합니다.")
        accel_owner = owner(bus, ACCEL)
        if current_owner and accel_owner:
            control = bus.get_object(accel_owner, "/component/plasmashell", introspect=False)
            shortcut_names = control.get_dbus_method("shortcutNames", COMPONENT)
            try:
                names = shortcut_names(timeout=1)
            except dbus.DBusException as error:
                # The component object is published just after KGlobalAccel starts.
                if error.get_dbus_name() not in (
                    "org.freedesktop.DBus.Error.UnknownObject",
                    "org.freedesktop.DBus.Error.UnknownMethod",
                ):
                    raise
            else:
                if isinstance(names, (list, tuple)) and action in names:
                    if (owner(bus, PLASMA) != shell_owner or owner(bus, NOTIFICATIONS) != shell_owner
                            or owner(bus, ACCEL) != accel_owner):
                        raise ServiceUnavailable("Plasma 알림 서비스가 변경되어 다시 시도해야 합니다.")
                    if not prepare_only:
                        control.get_dbus_method("invokeShortcut", COMPONENT)(action, signature="s", timeout=2)
                    return widget_id
        time.sleep(0.08)
    raise Unavailable("Plasma 알림 위젯의 활성화 동작을 준비하지 못했습니다.")


def main():
    parser = argparse.ArgumentParser(description="패널 없는 바탕 화면에서 KDE 알림 이력을 열거나 닫습니다.")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--ensure", action="store_true", help="패널 없는 바탕 화면에 알림 위젯을 준비합니다.")
    modes.add_argument("--prepare-transition", action="store_true",
                       help="기존 패널을 전환하기 전에 바탕 화면 알림 위젯을 준비합니다.")
    args = parser.parse_args()
    try:
        widget_id = prepare_or_open(dbus.SessionBus(), prepare_only=args.ensure or args.prepare_transition,
                                    in_transition=args.prepare_transition)
    except ServiceUnavailable as error:
        print(error, file=sys.stderr)
        return 2
    except Unavailable as error:
        print(error, file=sys.stderr)
        return 3
    except (dbus.DBusException, ValueError, TypeError):
        print("Plasma 바탕 화면과 통신할 수 없습니다.", file=sys.stderr)
        return 1
    print(widget_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())

