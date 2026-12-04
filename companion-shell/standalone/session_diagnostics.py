#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read-only diagnostic of the current experimental desktop session.

No bus service activation, no screenshot/recording request, no keyboard
capture, no systemd environment changes and no private application data.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

PORTAL = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
BUS = "org.freedesktop.DBus"
BUS_PATH = "/org/freedesktop/DBus"
INTERFACES = ("ScreenCast", "Screenshot", "FileChooser", "GlobalShortcuts")
NAMES = {"portal": PORTAL, "fcitx5": "org.fcitx.Fcitx5", "screensaver": "org.freedesktop.ScreenSaver"}


def query(args):
    result = subprocess.run(["busctl", "--user", "--auto-start=no", "--json=short", *args],
                            stdin=subprocess.DEVNULL, capture_output=True, check=True, text=True, timeout=3)
    data = json.loads(result.stdout)
    if not isinstance(data, dict):
        raise ValueError("invalid bus response")
    return data


def scalar(record, signature):
    if record.get("type") != signature:
        raise ValueError("unexpected bus signature")
    value = record.get("data")
    # busctl represents method reply arguments in an array, but get-property
    # can represent its single scalar directly.
    if isinstance(value, list):
        if len(value) != 1:
            raise ValueError("expected single argument")
        value = value[0]
    return value


def get_owner(name):
    try:
        value = scalar(query(["call", BUS, BUS_PATH, BUS, "NameHasOwner", "s", name]), "b")
        if type(value) is not bool:
            return None
        if not value:
            return False
        owner = scalar(query(["call", BUS, BUS_PATH, BUS, "GetNameOwner", "s", name]), "s")
        if isinstance(owner, str) and re.fullmatch(r":[0-9]+\.[0-9]+", owner):
            return owner
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def portal_versions(owner):
    versions = dict.fromkeys(INTERFACES)
    if not isinstance(owner, str):
        return versions
    # Use the unique bus name: if the service exits, do not activate a new one.
    for name in INTERFACES:
        try:
            value = scalar(query(["get-property", owner, PORTAL_PATH,
                                  "org.freedesktop.portal." + name, "version"]), "u")
            if type(value) is int and 0 < value <= 2**32 - 1:
                versions[name] = value
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    return versions


def socket_present(path):
    try:
        return path.is_absolute() and path.is_socket()
    except OSError:
        return False


def managed_state():
    # Read only the inherited private socket; never start a supervisor.
    if not os.environ.get("MARSHMALLOW_SESSION_CONTROL"):
        return "unmanaged"
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from bridge import managed_session_state
    return managed_session_state()


def diagnose():
    backend = os.environ.get("MARSHMALLOW_COMPOSITOR", "")
    if backend not in ("kwin", "wayfire", "labwc", "hyprland", "niri", "ext-toplevel"):
        backend = "unknown"
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or "")
    display = os.environ.get("WAYLAND_DISPLAY") or ""
    wayland = bool(display and socket_present(runtime / display))
    owners = {name: get_owner(bus_name) for name, bus_name in NAMES.items()}
    # Keep unique bus names and all local paths out of exported results.
    states = {name: "running" if isinstance(owner, str) else "not-running" if owner is False else "unknown"
              for name, owner in owners.items()}
    tools = {name: shutil.which(name) is not None for name in
             ("fcitx5", "fcitx5-remote", "pipewire", "wireplumber", "grim", "slurp", "swaylock", "spectacle")}
    known_ime = {"fcitx", "fcitx5", "ibus", "xim", "wayland", "none"}
    ime = {name: (os.environ[name] if os.environ[name] in known_ime else "other") if os.environ.get(name) else "unset"
           for name in ("GTK_IM_MODULE", "QT_IM_MODULE", "XMODIFIERS")}
    # XMODIFIERS conventionally includes @im=; expose only the known token.
    xmod = os.environ.get("XMODIFIERS", "")
    if xmod.startswith("@im=") and xmod[4:] in known_ime:
        ime["XMODIFIERS"] = xmod[4:]
    return {"schema": 1, "backend": backend, "waylandSocket": wayland,
            "pipewireSocket": socket_present(runtime / "pipewire-0"),
            "services": states, "managedSession": managed_state(), "portalVersions": portal_versions(owners["portal"]),
            "tools": tools, "imeEnvironment": ime,
            "note": "Read-only observations; running interfaces do not prove capture, lock or IME functionality."}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge",action="store_true",help="emit one shell response envelope")
    args=parser.parse_args(argv)
    if args.bridge and os.environ.get("MARSHMALLOW_STANDALONE")!="1":
        print(json.dumps({"ok":False,"error":"unsupported"}))
        return 1
    try:
        value=diagnose()
    except (OSError,ValueError,subprocess.SubprocessError):
        if not args.bridge:
            raise
        print(json.dumps({"ok":False,"error":"diagnostics-unavailable"}))
        return 1
    print(json.dumps({"ok":True,"value":value} if args.bridge else value,ensure_ascii=False,indent=None if args.bridge else 2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
