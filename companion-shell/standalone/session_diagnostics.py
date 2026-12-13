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
import selectors
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar, copy_context

PORTAL = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
BUS = "org.freedesktop.DBus"
BUS_PATH = "/org/freedesktop/DBus"
INTERFACES = ("ScreenCast", "Screenshot", "FileChooser", "GlobalShortcuts")
NAMES = {"portal": PORTAL, "fcitx5": "org.fcitx.Fcitx5", "screensaver": "org.freedesktop.ScreenSaver",
         "notifications": "org.freedesktop.Notifications", "tray": "org.kde.StatusNotifierWatcher",
         "impanel": "org.kde.impanel"}


QUERY_DEADLINE = ContextVar("diagnostics_deadline", default=None)


QUERY_OUTPUT_LIMIT = 256 * 1024
QUERY_JSON_DEPTH_LIMIT = 32
QUERY_WAIT_SLICE = 0.25
QUERY_REAP_TIMEOUT = 0.2


def _clock():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def _remaining(args, deadline, timeout):
    left = deadline - _clock()
    if left <= 0:
        raise subprocess.TimeoutExpired(args, timeout)
    return left


def _capture_busctl(args, *, deadline, timeout):
    """Read only stdout, bounded before allocation; never wait indefinitely to reap."""
    _remaining(args, deadline, timeout)
    child = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, bufsize=0)
    data = bytearray()
    try:
        with selectors.PollSelector() as selector:
            selector.register(child.stdout, selectors.EVENT_READ)
            while True:
                ready = selector.select(min(QUERY_WAIT_SLICE, _remaining(args, deadline, timeout)))
                _remaining(args, deadline, timeout)
                if not ready:
                    continue
                chunk = os.read(child.stdout.fileno(), min(65536, QUERY_OUTPUT_LIMIT+1-len(data)))
                _remaining(args, deadline, timeout)
                if not chunk:
                    break
                if len(data)+len(chunk) > QUERY_OUTPUT_LIMIT:
                    raise ValueError("bus response limit")
                data.extend(chunk)
        while True:
            try:
                code = child.wait(timeout=min(QUERY_WAIT_SLICE, _remaining(args, deadline, timeout)))
            except subprocess.TimeoutExpired:
                _remaining(args, deadline, timeout)
                continue
            _remaining(args, deadline, timeout)
            break
        if code:
            raise subprocess.CalledProcessError(code, args)
        return data.decode("utf-8")
    finally:
        try:
            child.stdout.close()
        finally:
            if child.poll() is None:
                try:
                    child.kill()
                    child.wait(timeout=QUERY_REAP_TIMEOUT)
                except (OSError, subprocess.TimeoutExpired):
                    # A driver/kernel stall cannot be forcibly reaped here.
                    pass


def _check_json_depth(raw):
    # Ignore delimiters within JSON strings, including escaped quotes and
    # backslashes. Syntax and matching delimiter types are checked by json.
    depth = 0
    quoted = False
    for match in re.finditer(r'\\.|["{}\[\]]', raw, re.DOTALL):
        token = match.group()
        if token == '"':
            quoted = not quoted
        elif not quoted:
            if token in ('{', '['):
                depth += 1
                if depth > QUERY_JSON_DEPTH_LIMIT:
                    raise ValueError("bus response nesting limit")
            elif token in ('}', ']'):
                depth -= 1
                if depth < 0:
                    raise ValueError("invalid bus response")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate bus response key")
        result[key] = value
    return result


def query(args):
    now = _clock()
    outer = QUERY_DEADLINE.get()
    deadline = min(now + 3, outer) if outer is not None else now + 3
    command = ["busctl", "--user", "--auto-start=no", "--json=short", *args]
    timeout = deadline - now
    _remaining(command, deadline, timeout)
    raw = _capture_busctl(command, deadline=deadline, timeout=timeout)
    _remaining(command, deadline, timeout)
    _check_json_depth(raw)
    _remaining(command, deadline, timeout)
    try:
        data = json.loads(raw, object_pairs_hook=_unique_object)
    except RecursionError as error:
        raise ValueError("invalid bus response") from error
    _remaining(command, deadline, timeout)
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


def ownership(name, owner):
    if owner is False:
        return "unavailable"
    if not isinstance(owner, str):
        return "unknown"
    try:
        pid = scalar(query(["call", BUS, BUS_PATH, BUS, "GetConnectionUnixProcessID", "s", owner]), "u")
        if type(pid) is not int or pid <= 0:
            return "unknown"
        proc = Path("/proc") / str(pid)
        if name == "fcitx5":
            expected = (proc / "exe").resolve(strict=True).name == "fcitx5"
        elif name == "impanel":
            expected = False
            exe = (proc / "exe").resolve(strict=True)
            if exe.name == "marshmallow-daemon":
                daemon = os.environ.get("MARSHMALLOW_DAEMON", "")
                args = (proc / "cmdline").read_bytes().split(b"\0")
                expected = bool(daemon) and exe == Path(daemon).resolve() and args[1:2] == [b"--kimpanel"]
            elif exe.name.startswith("python"):
                args = (proc / "cmdline").read_bytes().split(b"\0")
                helper = os.fsencode(Path(__file__).resolve().parents[1] / "kimpanel_bridge.py")
                expected = helper in args[1:3]
        else:
            # Controls launches this diagnostic directly from its shell process.
            exe = (proc / "exe").resolve(strict=True).name
            expected = exe in ("qs", "quickshell") and pid == os.getppid()
            if exe in ("qs", "quickshell") and not expected:
                args = (proc / "cmdline").read_bytes().split(b"\0")
                expected = os.fsencode(Path(__file__).resolve().parents[1] / "shell.qml") in args
        return "ready" if expected else "external-owner"
    except (OSError, ValueError, subprocess.SubprocessError):
        return "unknown"


def portal_version(owner, name):
    # Use the unique bus name: if the service exits, do not activate a new one.
    try:
        value = scalar(query(["get-property", owner, PORTAL_PATH,
                              "org.freedesktop.portal." + name, "version"]), "u")
        if type(value) is int and 0 < value <= 2**32 - 1:
            return value
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def portal_versions(owner):
    if not isinstance(owner, str):
        return dict.fromkeys(INTERFACES)
    # These four independent reads share the original diagnostic deadline,
    # including when called from the portal service's own worker.
    with ThreadPoolExecutor(max_workers=len(INTERFACES)) as pool:
        pending = {name: pool.submit(copy_context().run, portal_version, owner, name)
                   for name in INTERFACES}
        return {name: future.result() for name, future in pending.items()}


FCITX = "org.fcitx.Fcitx5"
CONTROLLER = "org.fcitx.Fcitx.Controller1"
ENGINE_ID = re.compile(r"[A-Za-z0-9_.+-]{1,128}")


def input_method_details(owner):
    """Observe only the configured current group, not text or input contexts."""
    if not isinstance(owner, str):
        return None
    def call(method, *args):
        return query(["call", owner, "/controller", CONTROLLER, method, *args])
    try:
        current = scalar(call("CurrentInputMethod"), "s")
        group = scalar(call("CurrentInputMethodGroup"), "s")
        if not isinstance(current, str) or (current and not ENGINE_ID.fullmatch(current)):
            return None
        if not isinstance(group, str) or not 0 < len(group) <= 256 or any(ord(ch) < 32 for ch in group):
            return None
        record = call("InputMethodGroupInfo", "s", group)
        data = record.get("data")
        if record.get("type") != "sa(ss)" or not isinstance(data, list) or len(data) != 2:
            return None
        layout, entries = data
        if not isinstance(layout, str) or not isinstance(entries, list) or len(entries) > 128:
            return None
        ids = []
        for entry in entries:
            if not isinstance(entry, list) or len(entry) != 2:
                return None
            name, override = entry
            if not isinstance(name, str) or not ENGINE_ID.fullmatch(name) or name in ids or not isinstance(override, str):
                return None
            ids.append(name)
        # Do not combine a prior group's list with another group's selection.
        if scalar(call("CurrentInputMethodGroup"), "s") != group:
            return None
        if scalar(call("CurrentInputMethod"), "s") != current or get_owner(FCITX) != owner:
            return None
        if current and current not in ids:
            return None
        # The arbitrary user-defined group name and layout overrides are
        # intentionally not exported, nor are any input-context strings.
        return {"current": current or None, "configured": ids}
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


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
    # Keep the full read under the QML process timeout even if several
    # services stall. Each unobserved optional value remains unknown.
    token = QUERY_DEADLINE.set(_clock() + 12)
    try:
        return collect()
    finally:
        QUERY_DEADLINE.reset(token)


OWNERSHIP_NAMES = ("notifications", "tray", "impanel", "fcitx5")


def observe_service(name, bus_name):
    owner = get_owner(bus_name)
    identity = ownership(name, owner) if name in OWNERSHIP_NAMES else None
    detail = (portal_versions(owner) if name == "portal" else
              input_method_details(owner) if name == "fcitx5" else None)
    if isinstance(owner, str) and (name in OWNERSHIP_NAMES or name == "portal"):
        # Dependent reads target a pinned unique name, which may still exist
        # after releasing the well-known name. Revalidate under the original
        # deadline before associating those results with the current service.
        current = get_owner(bus_name)
        if current != owner:
            owner = current
            identity = ("unavailable" if current is False else "unknown") if name in OWNERSHIP_NAMES else None
            detail = dict.fromkeys(INTERFACES) if name == "portal" else None
    return owner, identity, detail


def collect():
    backend = os.environ.get("MARSHMALLOW_COMPOSITOR", "")
    if backend not in ("kwin", "wayfire", "labwc", "hyprland", "niri", "ext-toplevel", "marshmallow"):
        backend = "unknown"
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or "")
    display = os.environ.get("WAYLAND_DISPLAY") or ""
    wayland = bool(display and socket_present(runtime / display))
    # Each service keeps its own owner and dependent reads. Copy the same
    # absolute deadline into every worker, not a new budget per service.
    with ThreadPoolExecutor(max_workers=len(NAMES)) as pool:
        pending = {name: pool.submit(copy_context().run, observe_service, name, bus_name)
                   for name, bus_name in NAMES.items()}
        # The supervisor socket is independent of the session bus. Keep its
        # lazy bridge import on the caller thread while the probes run.
        try:
            managed = managed_state()
        except (OSError, ValueError, ImportError, subprocess.SubprocessError):
            # An unavailable supervisor must not hide independent diagnostics.
            # Never export exception details (they can contain local paths).
            managed = "unavailable"
        observations = {name: future.result() for name, future in pending.items()}
    owners = {name: row[0] for name, row in observations.items()}
    # Keep unique bus names and all local paths out of exported results.
    states = {name: "running" if isinstance(owner, str) else "not-running" if owner is False else "unknown"
              for name, owner in owners.items()}
    tools = {name: shutil.which(name) is not None for name in
             ("fcitx5", "fcitx5-remote", "pipewire", "wireplumber", "grim", "slurp", "swaylock", "spectacle",
              # Night light helpers (standalone/NightLightState.qml).
              "hyprsunset", "gammastep", "wlsunset",
              # CUPS client tools for the printer card.
              "lpstat", "cancel",
              # Camera and screen-sharing indicators read the PipeWire graph with it.
              "pw-dump")}
    # Matches media_privacy.rs: what the in-use indicators can and cannot observe.
    camera = "pipewire" if tools["pw-dump"] else "unavailable"
    privacy = {"microphone": "pipewire", "camera": camera, "screen": camera,
               "undetected": ["direct-camera", "screencopy"]}
    known_ime = {"fcitx", "fcitx5", "ibus", "xim", "wayland", "none"}
    ime = {name: (os.environ[name] if os.environ[name] in known_ime else "other") if os.environ.get(name) else "unset"
           for name in ("GTK_IM_MODULE", "QT_IM_MODULE", "XMODIFIERS")}
    # XMODIFIERS conventionally includes @im=; expose only the known token.
    xmod = os.environ.get("XMODIFIERS", "")
    if xmod.startswith("@im=") and xmod[4:] in known_ime:
        ime["XMODIFIERS"] = xmod[4:]
    return {"schema": 1, "backend": backend, "waylandSocket": wayland,
            "pipewireSocket": socket_present(runtime / "pipewire-0"),
            "ownership": {name: observations[name][1] for name in OWNERSHIP_NAMES},
            "services": states, "managedSession": managed, "portalVersions": observations["portal"][2],
            "tools": tools, "imeEnvironment": ime,
            "inputMethods": observations["fcitx5"][2], "privacyIndicators": privacy,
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
