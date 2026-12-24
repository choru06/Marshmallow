#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Generate a disposable, opt-in display-manager/TTY session profile.

No installation, compositor start, systemd change, or existing config edit.
All generated files are inside a new directory owned by the caller.
"""
import argparse
from contextlib import contextmanager
import ctypes
import errno
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sys
import tempfile
import xml.etree.ElementTree as ET

BACKENDS = ("kwin", "wayfire", "labwc", "hyprland", "niri", "marshmallow")
# A deliberately narrow path alphabet works in Desktop Entry Exec, INI,
# Hyprlang and KDL without each parser applying different escaping.
SAFE_PATH = re.compile(r"/[A-Za-z0-9_./-]+")
ACTIONS = (("A", "apps"), ("W", "windows"), ("C", "controls"), ("D", "dock"))
# Everyday Super-key shortcuts. They call the shell directly, so they work
# whether or not touch gestures are enabled (Super+Shift+<key> keeps the
# gesture route for those who tuned it).
SHORTCUTS = (("A", "apps", "toggleApps"), ("W", "windows", "toggleWindows"),
             ("C", "controls", "toggleControls"), ("D", "dock", "toggleDock"),
             ("N", "notifications", "toggleNotifications"), ("I", "island", "toggleIsland"),
             ("L", "lock", "lockScreen"), ("E", "files", "openFileManager"),
             ("V", "clipboard", "openClipboard"))
# (name, modifier, reverse) for each switcher chord.
SWITCHERS = (("switcher", "super", False), ("switcher_alt", "alt", False),
             ("switcher_back", "super", True), ("switcher_alt_back", "alt", True))



# Keep custom bindings in a small grammar shared by all generated backends.
# The existing gesture, switcher, tap-Super and capture bindings stay reserved.
def shortcut_map(overrides=()):
    defaults = {slug: "Super+" + key for key, slug, _ in SHORTCUTS}
    allowed_plain = set(defaults.values())
    result = dict(defaults)
    seen = set()
    for item in overrides:
        if not isinstance(item, str) or "=" not in item:
            raise ValueError("Use --shortcut action=Super+Ctrl+K")
        slug, chord = item.split("=", 1)
        if slug not in defaults or slug in seen:
            raise ValueError("Unknown or repeated shortcut action: " + slug)
        parts = chord.strip().split("+")
        normalized = "+".join({"super": "Super", "ctrl": "Ctrl"}.get(p.lower(), p.upper()) for p in parts)
        if normalized not in allowed_plain and not re.fullmatch(r"Super\+Ctrl\+[A-Z]", normalized):
            raise ValueError("Use an existing Super+letter chord or Super+Ctrl+A-Z")
        result[slug] = normalized
        seen.add(slug)
    if len(set(result.values())) != len(result):
        raise ValueError("Shortcut collision: each action needs a different chord")
    return result


def render_shortcut(chord, backend, hypr_format="lua"):
    key = chord[-1]
    ctrl = "+Ctrl+" in chord
    if backend == "wayfire":
        return "<super> " + ("<ctrl> " if ctrl else "") + "KEY_" + key
    if backend == "labwc":
        return "W-" + ("C-" if ctrl else "") + key.lower()
    if backend == "hyprland":
        if hypr_format == "lua":
            return "SUPER + " + ("CTRL + " if ctrl else "") + key
        return "SUPER" + (" CTRL" if ctrl else "") + ", " + key
    return chord

def safe_path(path):
    value = str(path)
    if not SAFE_PATH.fullmatch(value) or ".." in path.parts:
        raise ValueError("Use an absolute path containing only ASCII letters, digits, / . _ -")
    return value


def configs(backend, profile, shell, gesture, hypr_format, *, shortcuts=(), task_manager=None):
    keymap = shortcut_map(shortcuts)
    if backend == "kwin" and shortcuts:
        raise ValueError("KWin custom shortcuts are not generated")
    if backend == "kwin":
        if task_manager is not None:
            raise ValueError("Task manager shortcut is not supported by KWin profiles")
        # The running KWin process starts the session application. Keep KWin
        # config separate; access to restricted Wayland globals remains policy.
        return {}
    shell_qml = str(Path(gesture).parents[1] / "shell.qml")
    ipc = ["qs", "ipc", "--path", shell_qml, "call", "marshmallow"]
    capture = [*ipc, "capture"]
    switch_args = {name: [*ipc, "switcher", "previous" if back else "next"] for name, _, back in SWITCHERS}
    switch = {name: " ".join(args) for name, args in switch_args.items()}
    keys = [(keymap[slug], slug, [*ipc, method]) for _, slug, method in SHORTCUTS]
    apps = " ".join([*ipc, "toggleApps"])
    region = " ".join([*capture, "region"])
    full = " ".join([*capture, "full"])
    if task_manager is not None:
        task_manager = safe_path(Path(task_manager))
    if backend == "marshmallow":
        # The compositor's TOML schema uses singular [[binding]] and argv
        # commands, so no shell quoting or command reinterpretation is needed.
        bindings = [(key, argv) for key, _, argv in keys]
        bindings += [("Super+Shift+" + key, [gesture, action]) for key, action in ACTIONS]
        bindings += [(("Super" if modifier == "super" else "Alt")
                      + ("+Shift" if back else "") + "+Tab", switch_args[name])
                     for name, modifier, back in SWITCHERS]
        bindings += [("Super+Shift+S", [*capture, "region"]), ("Print", [*capture, "full"])]
        if task_manager:
            bindings.append(("Ctrl+Shift+Escape", [task_manager]))
        lines = ["default_bindings = true", "", "[input]",
                 "tap_to_click = true", "natural_scroll = true"]
        for chord, argv in bindings:
            lines += ["", "[[binding]]", "keys = " + json.dumps(chord),
                      'action = "spawn"', "command = " + json.dumps(argv)]
        return {"config/marshmallow/compositor.toml": "\n".join(lines) + "\n"}
    if backend == "wayfire":
        lines = ["[core]", "plugins = ipc ipc-rules autostart command move resize place grid wm-actions decoration animate session-lock input-method-v1 xdg-activation shortcuts-inhibit",
                 "close_top_view = <alt> KEY_F4", "", "[autostart]",
                 "autostart_wf_shell = false", "marshmallow = " + shell, "", "[command]"]
        for key, action in ACTIONS:
            lines += ["binding_mm_" + action + " = <super> <shift> KEY_" + key,
                      "command_mm_" + action + " = " + gesture + " " + action]
        for key, slug, argv in keys:
            lines += ["binding_mm_key_" + slug + " = " + render_shortcut(key, backend), "command_mm_key_" + slug + " = " + " ".join(argv)]
        # A modifier-only binding fires when Super is tapped and released alone.
        lines += ["binding_mm_super = <super>", "command_mm_super = " + apps]
        for name, modifier, back in SWITCHERS:
            chord = "<" + modifier + "> " + ("<shift> " if back else "") + "KEY_TAB"
            lines += ["binding_mm_" + name + " = " + chord, "command_mm_" + name + " = " + switch[name]]
        lines += ["binding_mm_region = <super> <shift> KEY_S", "command_mm_region = " + region,
                  "binding_mm_full = KEY_SYSRQ", "command_mm_full = " + full]
        if task_manager:
            lines += ["binding_mm_task_manager = <ctrl> <shift> KEY_ESC",
                      "command_mm_task_manager = " + task_manager]
        # Enable an explicit, documented touchscreen experiment by editing
        # this disposable file; no system gesture binding is installed.
        lines += ["# binding_mm_apps = swipe 3 up", "# binding_mm_controls = swipe 3 down", ""]
        return {"wayfire.ini": "\n".join(lines)}
    if backend == "labwc":
        root = ET.Element("labwc_config")
        keyboard = ET.SubElement(root, "keyboard")
        ET.SubElement(keyboard, "default")
        bindings = [("W-S-" + key.lower(), gesture + " " + action) for key, action in ACTIONS]
        bindings += [(render_shortcut(key, backend), " ".join(argv)) for key, _, argv in keys]
        bindings += [(("W-" if modifier == "super" else "A-") + ("S-" if back else "") + "Tab", switch[name])
                     for name, modifier, back in SWITCHERS]
        if task_manager:
            bindings.append(("C-S-Escape", task_manager))
        for key, command in [*bindings, ("W-S-s", region), ("Print", full)]:
            bind = ET.SubElement(keyboard, "keybind", {"key": key})
            cmd = ET.SubElement(bind, "action", {"name": "Execute"})
            ET.SubElement(cmd, "command").text = command
        # labwc 0.7.2+: a tap of Super alone (released without another key).
        bind = ET.SubElement(keyboard, "keybind", {"key": "Super_L", "onRelease": "yes"})
        ET.SubElement(ET.SubElement(bind, "action", {"name": "Execute"}), "command").text = apps
        return {"labwc/rc.xml": ET.tostring(root, encoding="unicode") + "\n"}
    if backend == "hyprland":
        chords = [(("SUPER" if modifier == "super" else "ALT") + (" + SHIFT" if back else "") + " + Tab", switch[name])
                  for name, modifier, back in SWITCHERS]
        if hypr_format == "lua":
            lines = ['hl.on("hyprland.start", function() hl.exec_cmd(' + json.dumps(shell) + ') end)']
            for key, action in ACTIONS:
                lines.append('hl.bind("SUPER + SHIFT + ' + key + '", hl.dsp.exec_cmd(' + json.dumps(gesture + " " + action) + '))')
            for key, _, argv in keys:
                lines.append('hl.bind("' + render_shortcut(key, backend, hypr_format) + '", hl.dsp.exec_cmd(' + json.dumps(" ".join(argv)) + '))')
            # Super tapped alone opens the app library on release.
            lines.append('hl.bind("SUPER + Super_L", hl.dsp.exec_cmd(' + json.dumps(apps) + '), { release = true })')
            for key, command in [*chords, ("SUPER + SHIFT + S", region), ("Print", full)]:
                lines.append('hl.bind("' + key + '", hl.dsp.exec_cmd(' + json.dumps(command) + '))')
            # Native reset works even if the shell or bridge is unavailable.
            lines.append('hl.bind("SUPER + ALT + 0", function() hl.config({ cursor = { zoom_factor = 1 } }) end)')
            if task_manager:
                lines.append('hl.bind("CTRL + SHIFT + Escape", hl.dsp.exec_cmd(' + json.dumps(task_manager) + '))')
            lines += ['-- Optional touchpad experiment (not touchscreen):', '-- hl.gesture({ fingers = 4, direction = "up", action = function() hl.exec_cmd(' + json.dumps(gesture + " apps") + ') end })']
            return {"hyprland.lua": "\n".join(lines) + "\n"}
        lines = ["monitor = , preferred, auto, 1", "exec-once = " + shell]
        lines += ["bind = SUPER SHIFT, " + key + ", exec, " + gesture + " " + action for key, action in ACTIONS]
        lines += ["bind = " + render_shortcut(key, backend, hypr_format) + ", exec, " + " ".join(argv) for key, _, argv in keys]
        lines += ["bindr = SUPER, Super_L, exec, " + apps]
        lines += ["bind = " + chord.rsplit(" + ", 1)[0].replace(" + ", " ") + ", Tab, exec, " + command for chord, command in chords]
        lines += ["bind = SUPER SHIFT, S, exec, " + region, "bind = , Print, exec, " + full]
        lines.append("bind = SUPER ALT, 0, exec, hyprctl keyword cursor:zoom_factor 1")
        if task_manager:
            lines.append("bind = CTRL SHIFT, Escape, exec, " + task_manager)
        lines += ["# Optional touchpad gesture, Hyprland 0.51-0.54:", "# gesture = 4, up, dispatcher, exec, " + gesture + " apps"]
        return {"hyprland.conf": "\n".join(lines) + "\n"}
    spawn = lambda argv: "spawn " + " ".join(json.dumps(arg) for arg in argv) + ";"
    lines = ["spawn-at-startup " + json.dumps(shell), "binds {"]
    lines += ['    Mod+Shift+' + key + ' { spawn ' + json.dumps(gesture) + " " + json.dumps(action) + "; }" for key, action in ACTIONS]
    # niri has no modifier-only (tap Super) binding; Super+A opens the app library.
    lines += ["    " + render_shortcut(key, backend) + " { " + spawn(argv) + " }" for key, _, argv in keys]
    for key, mode in [("Super+Shift+S", "region"), ("Print", "full")]:
        lines.append("    " + key + " { " + spawn([*capture, mode]) + " }")
    for name, modifier, back in SWITCHERS:
        chord = ("Super" if modifier == "super" else "Alt") + ("+Shift" if back else "") + "+Tab"
        lines.append("    " + chord + " { " + spawn(switch_args[name]) + " }")
    if task_manager:
        lines.append("    Ctrl+Shift+Escape { " + spawn([task_manager]) + " }")
    lines += ["    Mod+Shift+Escape { quit; }", "}", ""]
    return {"niri.kdl": "\n".join(lines)}


def portal_preferences(backend):
    # Preferences for the disposable profile only, never a global configuration.
    # This does not install, activate or guarantee any portal implementation.
    choices = {
        "kwin": ("kde;gtk", "kde", "kde"),
        "wayfire": ("gtk", "wlr", "wlr"),
        "labwc": ("gtk", "wlr", "wlr"),
        "hyprland": ("gtk", "hyprland", "hyprland"),
        "niri": ("gtk", "gnome", "gnome"),
        "marshmallow": ("gtk", "wlr", "wlr"),
    }
    default, screencast, screenshot = choices[backend]
    return ("[preferred]\ndefault=" + default + "\n"
            "org.freedesktop.impl.portal.ScreenCast=" + screencast + "\n"
            "org.freedesktop.impl.portal.Screenshot=" + screenshot + "\n")


def launch_command(backend, profile, shell, hypr_format, session_bus="inherit"):
    if backend == "kwin":
        return ["kwin_wayland", "--xwayland", "--exit-with-session", shell]
    if backend == "wayfire":
        return ["wayfire", "-c", profile + "/wayfire.ini"]
    if backend == "labwc":
        return ["labwc", "--config-dir", profile + "/labwc", "--session", shell]
    if backend == "hyprland":
        return ["Hyprland", "--config", profile + "/hyprland." + hypr_format]
    if backend == "marshmallow":
        return ["marshmallow-compositor", "--backend", "headless", "--no-autostart",
                "--headless-gles", "--native-output", "auto", "auto", "--render-node", "auto",
                "--native-gbm", "--input-auto", "--native-resume", "--allow-active-takeover",
                "--spawn", shell]
    # Niri --session imports its environment into the user service manager.
    # The private-bus experiment must not perform that global import.
    return ["niri", *([] if session_bus == "private" else ["--session"]),
            "--config", profile + "/niri.kdl"]


def write_new(path, content, executable=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as out:
        out.write(content)
        out.flush()
        os.fchmod(out.fileno(), 0o700 if executable else 0o600)
        os.fsync(out.fileno())


def rename_noreplace(directory, source, target):
    # Linux's no-replace rename protects even an empty competing directory.
    rename = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
    if rename is None:
        raise OSError(errno.ENOSYS, "renameat2 unavailable")
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                       ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(directory, os.fsencode(source), directory, os.fsencode(target), 1):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), target)


def same_entry(directory, name, fd):
    try:
        return os.path.samestat(os.stat(name, dir_fd=directory, follow_symlinks=False), os.fstat(fd))
    except FileNotFoundError:
        return False


def check_parent(dest, directory):
    if (dest.parent.resolve(strict=True) != dest.parent
            or not os.path.samestat(dest.parent.stat(), os.fstat(directory))):
        raise OSError(errno.ESTALE, "Destination parent changed", str(dest.parent))


def sync_error(error):
    raise error


@contextmanager
def staged_profile(dest):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    directory = os.open(dest.parent, flags)
    try:
        check_parent(dest, directory)
        try:
            os.stat(dest.name, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise FileExistsError(errno.EEXIST, "Destination already exists", str(dest))
        # Pin both directories. All staging writes/cleanup stay under the
        # originally opened parent even if its public pathname is replaced.
        temporary = Path(tempfile.mkdtemp(prefix=".mallow-profile-", dir=f"/proc/self/fd/{directory}"))
        stage = os.open(temporary.name, flags, dir_fd=directory)
        published = False
        try:
            yield Path(f"/proc/self/fd/{stage}")
            # Sync files in write_new, then all directory entries bottom-up.
            for _, _, _, fd in os.fwalk(".", topdown=False, onerror=sync_error, dir_fd=stage):
                os.fsync(fd)
            check_parent(dest, directory)
            if not same_entry(directory, temporary.name, stage):
                raise OSError(errno.ESTALE, "Staging directory changed")
            rename_noreplace(directory, temporary.name, dest.name)
            published = True
            os.fsync(directory)
            check_parent(dest, directory)
            if not same_entry(directory, dest.name, stage):
                raise OSError(errno.ESTALE, "Published profile changed")
        finally:
            try:
                # Never delete the final profile after publication, even
                # when the directory sync or final verification fails.
                if not published and same_entry(directory, temporary.name, stage):
                    shutil.rmtree(temporary)
            finally:
                os.close(stage)
    finally:
        os.close(directory)


# dbus-run-session starts before the compositor selects its Wayland socket.
# Only the generated private-bus branch passes its address to this --spawn
# child. Never guess a bus from the user's runtime directory or call systemd.
PRIVATE_BUS_DISPLAY = r"""
update_private_display() {
    [ "$MARSHMALLOW_PRIVATE_STARTUP_BUS" = "${DBUS_SESSION_BUS_ADDRESS:-}" ] || return 1
    case "$DBUS_SESSION_BUS_ADDRESS" in
        *';'*) return 1 ;;
        unix:path=/*|unix:abstract=?*) ;;
        *) return 1 ;;
    esac
    [ "${MARSHMALLOW_STANDALONE:-}" = 1 ] &&
        [ "${MARSHMALLOW_COMPOSITOR:-}" = marshmallow ] && [ "${XDG_SESSION_TYPE:-}" = wayland ] &&
        [ -z "${WAYLAND_SOCKET+x}" ] || return 1
    case ${XDG_RUNTIME_DIR:-} in /*) ;; *) return 1 ;; esac
    case ${MARSHMALLOW_SESSION_CONTROL:-} in
        "${XDG_RUNTIME_DIR%/}"/mm-session-*/control) [ -S "$MARSHMALLOW_SESSION_CONTROL" ] || return 1 ;;
        *) return 1 ;;
    esac
    case ${WAYLAND_DISPLAY:-} in ''|-*|*/*) return 1 ;; esac
    [ -S "$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY" ] || return 1
    busctl --address="$DBUS_SESSION_BUS_ADDRESS" --timeout=2s call \
        org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus \
        UpdateActivationEnvironment 'a{ss}' 1 WAYLAND_DISPLAY "$WAYLAND_DISPLAY" >/dev/null 2>&1
}
if [ -n "${MARSHMALLOW_PRIVATE_STARTUP_BUS:-}" ]; then
    if update_private_display; then
        # Names the display and the bus, so a copy inherited elsewhere is void.
        export MARSHMALLOW_BUS_DISPLAY="$WAYLAND_DISPLAY@$DBUS_SESSION_BUS_ADDRESS"
    else
        echo 'Wayland activation environment update failed; D-Bus apps may not open.' >&2
    fi
fi
unset MARSHMALLOW_PRIVATE_STARTUP_BUS
"""


def generate(backend, destination, repo, hypr_format="lua", *, session_bus="inherit", sleep_guard=False, startup_apps=False, shortcuts=(), task_manager_python=None):
    keymap = shortcut_map(shortcuts)
    if backend == "kwin" and shortcuts:
        raise ValueError("KWin custom shortcuts are not generated")
    if backend not in BACKENDS or hypr_format not in ("lua", "conf"):
        raise ValueError("Unsupported backend or Hyprland config format")
    if session_bus not in ("inherit", "private"):
        raise ValueError("Unsupported session bus policy")
    if sleep_guard and backend == "kwin":
        raise ValueError("Experimental sleep guard requires a non-KWin swaylock session")
    dest = Path(destination)
    if not dest.is_absolute():
        raise ValueError("Destination must be absolute")
    repo = Path(repo).resolve(strict=True)
    root = safe_path(dest)
    safe_path(repo)
    start = safe_path(repo / "companion-shell/standalone/start.sh")
    gesture = safe_path(repo / "companion-shell/standalone/gesture.sh")
    supervisor = safe_path(repo / "companion-shell/standalone/session_supervisor.py")
    bundled_daemon = safe_path(repo / "companion-shell/bin/marshmallow-daemon")
    built_daemon = safe_path(repo / "build/standalone-rust/release/marshmallow-daemon")
    if not Path(start).is_file() or not Path(gesture).is_file() or not Path(supervisor).is_file():
        raise ValueError("Incomplete Marshmallow source directory")
    if sleep_guard and not (repo / "companion-shell/sleep_guard.py").is_file():
        raise ValueError("Missing experimental sleep guard")
    task_manager = None
    if task_manager_python is not None:
        if backend == "kwin":
            raise ValueError("Task manager shortcut is not supported by KWin profiles")
        python = safe_path(Path(task_manager_python))
        if (not Path(python).is_file() or not os.access(python, os.X_OK)
                or not (repo / "apps/native/qml/Processes.qml").is_file()):
            raise ValueError("Missing task manager or executable Python interpreter")
        task_manager = root + "/task-manager.sh"
    # Existing directories (even empty ones), symlinks and files are refused.
    # Restrict creation to one new private leaf in an existing parent.
    if dest.parent.resolve(strict=True) != dest.parent:
        raise ValueError("Destination parent must be a canonical directory")
    files = []
    child = root + "/shell.sh"
    desktop = {"kwin": "KDE", "wayfire": "Wayfire", "labwc": "labwc", "hyprland": "Hyprland", "niri": "niri", "marshmallow": "marshmallow"}[backend]
    cmd = launch_command(backend, root, child, hypr_format, session_bus)
    # Advertise only bindings actually generated by this profile version.
    # Do not claim these shortcuts in a manual or KWin session.
    shortcut_marker = ("export MARSHMALLOW_PROFILE_SHORTCUTS=2\n" if backend != "kwin"
                       else "unset MARSHMALLOW_PROFILE_SHORTCUTS\n")
    shortcut_marker += ("export MARSHMALLOW_MAGNIFIER_RESET=1\n" if backend == "hyprland"
                        else "unset MARSHMALLOW_MAGNIFIER_RESET\n")
    shortcut_marker += ("export MARSHMALLOW_PROFILE_KEYMAP=" + shlex.quote(json.dumps(keymap, separators=(",", ":"))) + "\n"
                        if backend != "kwin" else "unset MARSHMALLOW_PROFILE_KEYMAP\n")
    shortcut_marker += ("export MARSHMALLOW_TASK_MANAGER_SHORTCUT=1\n" if task_manager
                        else "unset MARSHMALLOW_TASK_MANAGER_SHORTCUT\n")
    # Manual launches also need the compositor display. Only the branch that
    # creates a private bus at login sets the matching address marker.
    publish_private_display = backend == "marshmallow"
    files.append(("shell.sh", "#!/bin/sh\nset -eu\n" + shortcut_marker
              + (PRIVATE_BUS_DISPLAY if publish_private_display else "")
              + "exec " + shlex.quote(start) + " --run\n", True))
    login = """#!/bin/sh
set -eu
# Do not accidentally replace a running graphical session.
if [ -n "${WAYLAND_DISPLAY:-}" ] || [ -n "${DISPLAY:-}" ] || [ -n "${WAYLAND_SOCKET:-}" ]; then
    echo 'Start from a fresh TTY or display-manager Wayland session, not inside a desktop.' >&2
    exit 1
fi
[ "$(id -u)" != 0 ] || { echo 'Do not run as root.' >&2; exit 1; }
command -v qs >/dev/null && command -v python3 >/dev/null && command -v busctl >/dev/null || { echo 'Missing shell dependency.' >&2; exit 1; }
"""
    login += "command -v " + shlex.quote(cmd[0]) + " >/dev/null || { echo 'Missing compositor.' >&2; exit 1; }\n"
    # Resolve at login rather than generation, so a later build or installed
    # bundle works and an explicit override is never silently ignored.
    login += """if [ -n "${MARSHMALLOW_DAEMON:-}" ]; then
    candidate=$MARSHMALLOW_DAEMON
elif [ -x """ + shlex.quote(bundled_daemon) + """ ]; then
    candidate=""" + shlex.quote(bundled_daemon) + """
elif [ -x """ + shlex.quote(built_daemon) + """ ]; then
    candidate=""" + shlex.quote(built_daemon) + """
else
    candidate=marshmallow-daemon
fi
daemon=$(command -v "$candidate") || { echo 'Rust daemon not found.' >&2; exit 1; }
case "$daemon" in
    /*) [ -f "$daemon" ] && [ -x "$daemon" ] || { echo 'Rust daemon is not executable.' >&2; exit 1; } ;;
    *) echo 'Rust daemon must resolve to an absolute executable path.' >&2; exit 1 ;;
esac
export MARSHMALLOW_DAEMON="$daemon"
"""
    login += "export XDG_CONFIG_HOME=" + shlex.quote(root + "/config") + "\n"
    login += "export XDG_CURRENT_DESKTOP=" + desktop + "\nexport XDG_SESSION_DESKTOP=" + desktop + "\nexport XDG_SESSION_TYPE=wayland\n"
    login += "export MARSHMALLOW_STANDALONE=1\nexport MARSHMALLOW_COMPOSITOR=" + backend + "\n"
    login += "unset KDE_FULL_SESSION KDE_SESSION_VERSION KDE_SESSION_UID HYPRLAND_INSTANCE_SIGNATURE NIRI_SOCKET WAYFIRE_SOCKET MARSHMALLOW_SESSION_CONTROL MARSHMALLOW_HYPRLAND_FORMAT\n"
    login += "unset MARSHMALLOW_SLEEP_GUARD\n"
    login += "unset MARSHMALLOW_STARTUP_APPS\n"
    if startup_apps:
        login += "export MARSHMALLOW_STARTUP_APPS=1\n"
    if sleep_guard:
        login += "export MARSHMALLOW_SLEEP_GUARD=1\n"
    if backend == "hyprland":
        login += "export MARSHMALLOW_HYPRLAND_FORMAT=" + hypr_format + "\n"
    command = " ".join(shlex.quote(arg) for arg in ["python3", "-B", supervisor, "--", *cmd])
    if backend == "marshmallow":
        # Probe at login: installing/removing satellite after generation must
        # take effect without regenerating this profile. Keep argv boundaries.
        # Without it X11-only apps cannot open: log it, and let the shell
        # launcher (start.sh --run) show a desktop notification.
        login += ("set --\nunset MARSHMALLOW_XWAYLAND_MISSING\n"
                  "if command -v xwayland-satellite >/dev/null 2>&1; then\n    set -- --xwayland-satellite\n"
                  "else\n    export MARSHMALLOW_XWAYLAND_MISSING=1\n"
                  "    echo 'xwayland-satellite not found; X11-only apps will not open. "
                  "Install the xwayland-satellite package.' >&2\nfi\n")
        command += ' "$@"'
    private_bus = ("command -v dbus-run-session >/dev/null || { echo 'Missing dbus-run-session.' >&2; exit 1; }\n"
                   "unset DBUS_SESSION_BUS_ADDRESS DBUS_SESSION_BUS_PID DBUS_SESSION_BUS_WINDOWID DBUS_STARTER_ADDRESS DBUS_STARTER_BUS_TYPE\n")
    if publish_private_display:
        login += "unset MARSHMALLOW_PRIVATE_STARTUP_BUS\n"
        # Mirror the compositor's child environment before the bus snapshots
        # it. Even an empty WAYLAND_SOCKET takes precedence in libwayland.
        private_bus += "unset WAYLAND_DISPLAY WAYLAND_SOCKET DISPLAY XDG_ACTIVATION_TOKEN DESKTOP_STARTUP_ID\n"
        private_bus += ("exec dbus-run-session -- /bin/sh -c "
                        "'export MARSHMALLOW_PRIVATE_STARTUP_BUS=\"${DBUS_SESSION_BUS_ADDRESS:?}\"; exec \"$@\"' sh "
                        + command + "\n")
    else:
        private_bus += "exec dbus-run-session -- " + command + "\n"
    if session_bus == "private":
        login += private_bus
    else:
        # Preserve existing login behavior when compatibility is requested.
        login += 'if [ -z "${DBUS_SESSION_BUS_ADDRESS:-}" ]; then\n' + private_bus + 'fi\nexec ' + command + '\n'
    files.append(("login.sh", login, True))
    files.append(("config/xdg-desktop-portal/portals.conf", portal_preferences(backend), False))
    if task_manager:
        files.append(("task-manager.sh", "#!/bin/sh\nset -eu\ncd " + shlex.quote(str(repo))
                  + "\nexec " + shlex.quote(python) + " -E -s -B -m apps.native processes\n", True))
    for name, content in configs(backend, root, child, gesture, hypr_format, shortcuts=shortcuts, task_manager=task_manager).items():
        files.append((name, content, False))
    # Display manager installation is a separate, explicit admin operation.
    entry = ("[Desktop Entry]\nType=Application\nName=Marshmallow (" + backend + " experimental)\n"
             "Comment=Disposable standalone compositor test session\nExec=" + root + "/login.sh\n"
             "TryExec=" + root + "/login.sh\nDesktopNames=" + desktop + ";\n")
    files.append(("marshmallow-" + backend + ".desktop", entry, False))
    files.append(("profile.json", json.dumps({"version": 1, "backend": backend, "repo": str(repo),
              "command": cmd, "configuration": root + "/config", "sessionBus": session_bus, "sleepGuard": bool(sleep_guard), "startupApps": bool(startup_apps),
              "hyprlandFormat": hypr_format if backend == "hyprland" else None,
              "shortcuts": keymap if backend != "kwin" else {},
              **({"taskManagerShortcut": "Ctrl+Shift+Escape"} if task_manager else {})}, indent=2) + "\n", False))
    with staged_profile(dest) as stage:
        (stage / "config").mkdir(mode=0o700)
        for name, content, executable in files:
            write_new(stage / name, content, executable)
    return dest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backend", choices=BACKENDS)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--hyprland-format", choices=("lua", "conf"), default="lua")
    parser.add_argument("--session-bus", choices=("inherit", "private"), default="inherit",
                        help="reuse the login bus or start an experimental private session bus")
    parser.add_argument("--sleep-guard", action="store_true",
                        help="experimental swayidle before-sleep lock in non-KWin managed sessions")
    parser.add_argument("--startup-apps", action="store_true",
                        help="opt in to profile-local startup app selections")
    parser.add_argument("--shortcut", action="append", default=[], metavar="ACTION=CHORD",
                        help="override a generated shell shortcut; repeat to configure several")
    parser.add_argument("--task-manager-python", type=Path,
                        help="opt-in Ctrl+Shift+Escape; absolute Python with PySide6 installed")
    args = parser.parse_args(argv)
    try:
        directory = generate(args.backend, args.output, Path(__file__).resolve().parents[2], args.hyprland_format,
                             session_bus=args.session_bus, sleep_guard=args.sleep_guard,
                             startup_apps=args.startup_apps, shortcuts=args.shortcut, task_manager_python=args.task_manager_python)
    except (OSError, ValueError) as error:
        print("profile generation failed: " + str(error), file=sys.stderr)
        return 1
    print("Generated experimental profile: " + str(directory))
    print("Review the generated files before running login.sh from a fresh session.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
