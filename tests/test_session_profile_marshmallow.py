#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Marshmallow backend contracts; POSIX execution is skipped on Windows."""
import configparser
import importlib.util
import json
import os
from pathlib import Path
import shlex
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]
STANDALONE = ROOT / "companion-shell/standalone"


def load_module(name):
    spec = importlib.util.spec_from_file_location(name, STANDALONE / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


profile = load_module("session_profile")
POSIX = os.name == "posix" and shutil.which("sh") is not None


class MarshmallowProfileTests(unittest.TestCase):
    def test_display_manager_uses_native_kms(self):
        entry = configparser.ConfigParser(interpolation=None)
        entry.read(STANDALONE / "marshmallow.desktop", encoding="utf-8")
        desktop = entry["Desktop Entry"]
        self.assertEqual(desktop["Exec"], "marshmallow-session --native")
        self.assertEqual(desktop["TryExec"], "marshmallow-compositor")
        self.assertEqual(desktop["Type"], "Application")
        self.assertEqual(desktop["DesktopNames"], "marshmallow")

    def test_display_manager_offers_a_safe_mode_entry(self):
        entry = configparser.ConfigParser(interpolation=None)
        entry.optionxform = str
        entry.read(STANDALONE / "marshmallow-safe-mode.desktop", encoding="utf-8")
        desktop = entry["Desktop Entry"]
        self.assertEqual(desktop["Name"], "Marshmallow (Safe Mode)")
        self.assertEqual(desktop["Name[ko]"], "Marshmallow (안전 모드)")
        self.assertTrue(desktop["Comment"])
        self.assertTrue(desktop["Comment[ko]"])
        self.assertEqual(desktop["Exec"], "marshmallow-session --native --safe-mode")
        self.assertEqual(desktop["Type"], "Application")
        normal = configparser.ConfigParser(interpolation=None)
        normal.read(STANDALONE / "marshmallow.desktop", encoding="utf-8")
        for key in ("TryExec", "DesktopNames"):
            self.assertEqual(desktop[key], normal["Desktop Entry"][key])

    @unittest.skipUnless(POSIX, "profile paths use POSIX grammar")
    def test_config_uses_compositor_schema_and_shell_actions(self):
        files = profile.configs("marshmallow", "/tmp/profile", "/tmp/profile/shell.sh",
                                "/src/companion-shell/standalone/gesture.sh", "lua",
                                shortcuts=["apps=Super+Ctrl+K"],
                                task_manager="/tmp/profile/task-manager.sh")
        self.assertEqual(set(files), {"config/marshmallow/compositor.toml"})
        config = tomllib.loads(files["config/marshmallow/compositor.toml"])
        self.assertTrue(config["default_bindings"])
        self.assertEqual(config["input"], {"tap_to_click": True, "natural_scroll": True})
        bindings = {item["keys"]: item for item in config["binding"]}
        self.assertEqual(len(bindings), len(config["binding"]))
        ipc = ["qs", "ipc", "--path", "/src/companion-shell/shell.qml", "call", "marshmallow"]
        for chord, argv in {
            "Super+Ctrl+K": [*ipc, "toggleApps"],
            "Super+W": [*ipc, "toggleWindows"],
            "Super+C": [*ipc, "toggleControls"],
            "Super+D": [*ipc, "toggleDock"],
            "Super+N": [*ipc, "toggleNotifications"],
            "Super+I": [*ipc, "toggleIsland"],
            "Super+L": [*ipc, "lockScreen"],
            "Super+E": [*ipc, "openFileManager"],
            "Super+V": [*ipc, "openClipboard"],
            "Super+Shift+A": ["/src/companion-shell/standalone/gesture.sh", "apps"],
            "Super+Shift+W": ["/src/companion-shell/standalone/gesture.sh", "windows"],
            "Super+Shift+C": ["/src/companion-shell/standalone/gesture.sh", "controls"],
            "Super+Shift+D": ["/src/companion-shell/standalone/gesture.sh", "dock"],
            "Super+Tab": [*ipc, "switcher", "next"],
            "Alt+Tab": [*ipc, "switcher", "next"],
            "Super+Shift+Tab": [*ipc, "switcher", "previous"],
            "Alt+Shift+Tab": [*ipc, "switcher", "previous"],
            "Super+Shift+S": [*ipc, "capture", "region"],
            "Print": [*ipc, "capture", "full"],
            "Ctrl+Shift+Escape": ["/tmp/profile/task-manager.sh"],
        }.items():
            self.assertEqual(bindings[chord], {"keys": chord, "action": "spawn", "command": argv})

    @unittest.skipUnless(POSIX, "profile publishing requires Linux/POSIX")
    def test_cli_generates_native_profile_and_valid_scripts(self):
        with tempfile.TemporaryDirectory(prefix="mm-native-profile-") as folder:
            dest = Path(folder) / "profile"
            result = subprocess.run([sys.executable, "-B", str(STANDALONE / "session_profile.py"),
                                     "marshmallow", "--output", str(dest), "--session-bus", "private",
                                     "--sleep-guard", "--startup-apps"], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads((dest / "profile.json").read_text())
            self.assertEqual(data["backend"], "marshmallow")
            self.assertEqual(data["configuration"], str(dest / "config"))
            self.assertEqual(data["sessionBus"], "private")
            self.assertTrue(data["sleepGuard"])
            self.assertTrue(data["startupApps"])
            expected = ["marshmallow-compositor", "--backend", "headless", "--no-autostart",
                        "--headless-gles", "--native-output", "auto", "auto", "--render-node", "auto",
                        "--native-gbm", "--input-auto", "--native-resume", "--allow-active-takeover",
                        "--spawn", str(dest / "shell.sh")]
            self.assertEqual(data["command"], expected)
            for filename in ("login.sh", "shell.sh"):
                subprocess.run(["sh", "-n", str(dest / filename)], check=True)
                self.assertTrue(os.access(dest / filename, os.X_OK))
            login = (dest / "login.sh").read_text()
            self.assertIn("exec dbus-run-session -- ", login)
            self.assertIn("export MARSHMALLOW_SLEEP_GUARD=1", login)
            self.assertIn("export MARSHMALLOW_STARTUP_APPS=1", login)
            self.assertTrue((dest / "marshmallow-marshmallow.desktop").is_file())
            tomllib.loads((dest / "config/marshmallow/compositor.toml").read_text())

    @unittest.skipUnless(POSIX, "login execution requires Linux/POSIX")
    def test_login_resolves_xwayland_at_runtime_and_preserves_bus_policy(self):
        with tempfile.TemporaryDirectory(prefix="mm-native-login-") as folder:
            root = Path(folder)
            tools = root / "bin"
            tools.mkdir()
            (tools / "id").symlink_to(shutil.which("id"))
            def tool(name, text):
                path = tools / name
                path.write_text(text)
                path.chmod(0o755)
                return path
            for name in ("qs", "busctl", "marshmallow-daemon", "marshmallow-compositor"):
                tool(name, "#!/bin/sh\nexit 0\n")
            tool("dbus-run-session", '#!/bin/sh\nshift\nexport DBUS_SESSION_BUS_ADDRESS=private-test\nexec "$@"\n')
            # Stop at the supervisor boundary; never start a compositor.
            tool("python3", "#!" + sys.executable + "\nimport json, os, sys\n"
                 "print(json.dumps({'argv': sys.argv[1:], 'bus': os.environ.get('DBUS_SESSION_BUS_ADDRESS'), "
                 "'backend': os.environ.get('MARSHMALLOW_COMPOSITOR'), "
                 "'xwayland_missing': os.environ.get('MARSHMALLOW_XWAYLAND_MISSING')}))\n")
            env = {**os.environ, "PATH": str(tools), "MARSHMALLOW_DAEMON": str(tools / "marshmallow-daemon"),
                   "DBUS_SESSION_BUS_ADDRESS": "inherited-test",
                   # A stale value from the parent must never survive login.
                   "MARSHMALLOW_XWAYLAND_MISSING": "1"}
            for name in ("WAYLAND_DISPLAY", "DISPLAY", "WAYLAND_SOCKET"):
                env.pop(name, None)
            for policy in ("inherit", "private"):
                dest = profile.generate("marshmallow", root / policy, ROOT, session_bus=policy)
                for installed in (False, True):
                    with self.subTest(policy=policy, xwayland=installed):
                        if installed:
                            tool("xwayland-satellite", "#!/bin/sh\nexit 0\n")
                        result = subprocess.run([shutil.which("sh"), str(dest / "login.sh")],
                                                env=env, capture_output=True, text=True, timeout=10)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        data = json.loads(result.stdout)
                        self.assertEqual(data["bus"], "inherited-test" if policy == "inherit" else "private-test")
                        self.assertEqual(data["backend"], "marshmallow")
                        args = data["argv"]
                        self.assertIn("--allow-active-takeover", args)
                        self.assertEqual(args[args.index("--spawn") + 1], str(dest / "shell.sh"))
                        self.assertEqual("--xwayland-satellite" in args, installed)
                        # Missing satellite is said out loud and handed to start.sh.
                        self.assertEqual(data["xwayland_missing"], None if installed else "1")
                        self.assertEqual("X11-only apps will not open" in result.stderr, not installed)
                (tools / "xwayland-satellite").unlink()


@unittest.skipUnless(sys.platform.startswith("linux"), "generated login uses Linux socket paths")
class PrivateStartupActivationTests(unittest.TestCase):
    """Run both generated scripts; no real bus, compositor or desktop session."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="mm-activation-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.tools = self.root / "bin"
        self.tools.mkdir()
        self.repo = self.root / "repo"
        standalone = self.repo / "companion-shell/standalone"
        standalone.mkdir(parents=True)
        (standalone / "gesture.sh").touch()
        (standalone / "session_supervisor.py").touch()
        self.control = self.root / "mm-session-test/control"
        self.control.parent.mkdir(mode=0o700)
        # Only the file types are needed. No listeners or host bus access.
        for path in (self.control, self.root / "wayland-73"):
            os.mknod(path, stat.S_IFSOCK | 0o600)
        self.private = "unix:path=" + str(self.root / "private-bus")
        self.outer = "unix:path=" + str(self.root / "outer")
        self.trace = self.root / "trace"
        self.env = {"PATH": str(self.tools), "HOME": str(self.root), "XDG_RUNTIME_DIR": str(self.root),
                    "TRACE": str(self.trace), "DBUS_SESSION_BUS_ADDRESS": self.outer}
        for name in ("qs", "marshmallow-daemon"):
            self.tool(name, "exit 99")
        self.tool("id", "echo 1000")
        self.tool("dbus-run-session", """
[ "$1" = -- ] && [ -z "${DBUS_SESSION_BUS_ADDRESS+x}" ] || exit 91
if [ -n "${CHECK_ENV:-}" ]; then
    [ -z "${WAYLAND_DISPLAY+x}${DISPLAY+x}${WAYLAND_SOCKET+x}" ] && \\
    [ -z "${XDG_ACTIVATION_TOKEN+x}${DESKTOP_STARTUP_ID+x}${MARSHMALLOW_PRIVATE_STARTUP_BUS+x}" ] || \\
        echo stale >> "$TRACE"
fi
shift
export DBUS_SESSION_BUS_ADDRESS="${TEST_BUS:-unix:path=$XDG_RUNTIME_DIR/private-bus}"
exec "$@"
""")
        self.tool("python3", """
[ "$1" = -B ] && [ "$3" = -- ] || exit 92
shift 3
export MARSHMALLOW_SESSION_CONTROL="$XDG_RUNTIME_DIR/mm-session-test/control"
exec "$@"
""")
        for name in ("marshmallow-compositor", "labwc"):
            self.tool(name, """
while [ "$#" -gt 1 ]; do
    case "$1" in
        --spawn|--session)
            unset WAYLAND_SOCKET
            export WAYLAND_DISPLAY=wayland-73 DISPLAY=:73
            if [ -n "${NO_TOOLS:-}" ]; then export PATH="$XDG_RUNTIME_DIR/empty"; fi
            if [ -n "${REPLACE_BUS:-}" ]; then export DBUS_SESSION_BUS_ADDRESS="$REPLACE_BUS"; fi
            exec "$2" ;;
    esac
    shift
done
exit 93
""")
        self.tool("busctl", """
{ printf 'update'; printf '|%s' "$@"; printf '\\n'; } >> "$TRACE"
exit "${UPDATE_STATUS:-0}"
""")
        for name in ("systemctl", "dbus-update-activation-environment"):
            self.tool(name, 'echo "unexpected $0" >> "$TRACE"')
        self.tool(standalone / "start.sh", """
printf 'start|%s|%s|%s|%s|%s\\n' "$*" "$DBUS_SESSION_BUS_ADDRESS" "$WAYLAND_DISPLAY" \\
    "${MARSHMALLOW_STARTUP_APPS-unset}" "${MARSHMALLOW_PRIVATE_STARTUP_BUS-unset}" >> "$TRACE"
printf '%s\\n' "${MARSHMALLOW_BUS_DISPLAY-unset}" >> "$TRACE.bus"
if [ "${RESTART:-}" = 1 ]; then
    unset RESTART
    exec "$XDG_CONFIG_HOME/../shell.sh"
fi
""")

    def tool(self, name, body):
        path = self.tools / name
        path.write_text("#!/bin/sh\nset -eu\n" + body + "\n", encoding="utf-8")
        path.chmod(0o700)

    def run_profile(self, name, *, policy="private", startup=True, backend="marshmallow", **env):
        dest = profile.generate(backend, self.root / name, self.repo, session_bus=policy, startup_apps=startup)
        self.trace.write_text("")
        self.bus_display = Path(str(self.trace) + ".bus")
        self.bus_display.write_text("")
        result = subprocess.run([dest / "login.sh"], env={**self.env, **env},
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        return self.trace.read_text().splitlines(), result.stderr

    def update(self, address=None):
        return "|".join(["update", "--address=" + (address or self.private), "--timeout=2s", "call",
                         "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                         "UpdateActivationEnvironment", "a{ss}", "1", "WAYLAND_DISPLAY", "wayland-73"])

    def start(self, address, startup="1"):
        return f"start|--run|{address}|wayland-73|{startup}|unset"

    def test_private_bus_gets_only_compositor_display_before_start_not_on_shell_restart(self):
        for policy, address in (("private", self.outer), ("inherit", "")):
            with self.subTest(policy=policy):
                trace, _ = self.run_profile(policy, policy=policy, DBUS_SESSION_BUS_ADDRESS=address, RESTART="1")
                self.assertEqual(trace, [self.update(), self.start(self.private), self.start(self.private)])
                self.assertEqual(self.bus_display.read_text().splitlines(), ["wayland-73@" + self.private] * 2)

    def test_private_bus_accepts_abstract_address_but_not_a_list(self):
        address = "unix:abstract=/tmp/mm-test,guid=0123456789abcdef0123456789abcdef"
        trace, _ = self.run_profile("abstract", TEST_BUS=address)
        self.assertEqual(trace, [self.update(address), self.start(address)])
        multiple = self.private + ";" + self.outer
        trace, _ = self.run_profile("multiple", TEST_BUS=multiple)
        self.assertEqual(trace, [self.start(multiple)])

    def test_private_bus_does_not_inherit_stale_display_or_activation_tokens(self):
        trace, _ = self.run_profile("clean", CHECK_ENV="1", WAYLAND_DISPLAY="", DISPLAY="", WAYLAND_SOCKET="",
                                    XDG_ACTIVATION_TOKEN="old-token", DESKTOP_STARTUP_ID="old-start",
                                    MARSHMALLOW_PRIVATE_STARTUP_BUS=self.outer)
        self.assertEqual(trace, [self.update(), self.start(self.private)])

    def test_manual_apps_get_private_display_without_enabling_startup(self):
        # A missing address, not just an empty one, is common at a fresh TTY.
        self.env.pop("DBUS_SESSION_BUS_ADDRESS")
        for name, policy, env in (
            ("private", "private", {"DBUS_SESSION_BUS_ADDRESS": self.outer}),
            ("missing", "inherit", {}),
            ("empty", "inherit", {"DBUS_SESSION_BUS_ADDRESS": ""}),
        ):
            with self.subTest(name=name):
                trace, _ = self.run_profile(name, policy=policy, startup=False, RESTART="1",
                                            MARSHMALLOW_STARTUP_APPS="1", **env)
                start = self.start(self.private, "unset")
                self.assertEqual(trace, [self.update(), start, start])

    def test_inherited_bus_and_other_backends_never_update(self):
        inherited = {"policy": "inherit", "MARSHMALLOW_PRIVATE_STARTUP_BUS": self.outer}
        for name, options, bus, startup in (
            ("existing", inherited, self.outer, "1"),
            ("existing-off", {**inherited, "startup": False}, self.outer, "unset"),
            ("other", {"backend": "labwc"}, self.private, "1"),
            ("other-off", {"backend": "labwc", "startup": False}, self.private, "unset"),
        ):
            with self.subTest(name=name):
                trace, _ = self.run_profile(name, **options, MARSHMALLOW_STARTUP_APPS="1")
                self.assertEqual(trace, [self.start(bus, startup)])
                self.assertEqual(self.bus_display.read_text(), "unset\n")

    def test_changed_bus_or_missing_socket_does_not_update(self):
        trace, _ = self.run_profile("replaced", REPLACE_BUS=self.outer)
        self.assertEqual(trace, [self.start(self.outer)])
        for path in (self.control, self.root / "wayland-73"):
            with self.subTest(path=path):
                path.unlink()
                trace, _ = self.run_profile("no-" + path.name)
                self.assertEqual(trace, [self.start(self.private)])
                os.mknod(path, stat.S_IFSOCK | 0o600)

    def test_update_failure_warns_but_still_passes_control_to_start_script_once(self):
        trace, stderr = self.run_profile("failed", UPDATE_STATUS="1")
        self.assertEqual(trace, [self.update(), self.start(self.private)])
        self.assertEqual(self.bus_display.read_text(), "unset\n")
        self.assertIn("Wayland activation", stderr)
        # Login already checked busctl. If tools disappear afterwards, real
        # start.sh still enforces its dependencies; only test the handoff here.
        trace, stderr = self.run_profile("lost-tool", NO_TOOLS="1")
        self.assertEqual(trace, [self.start(self.private)])
        self.assertIn("Wayland activation", stderr)


@unittest.skipUnless(POSIX, "launcher execution requires POSIX sh")
class MarshmallowLauncherTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="mm-launcher-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.tools = self.root / "bin"
        self.tools.mkdir()
        for tool in ("dirname", "find", "sed", "cat", "mkdir", "mv"):
            source = shutil.which(tool)
            if source:
                (self.tools / tool).symlink_to(source)
        self.env = {**os.environ, "PATH": str(self.tools), "HOME": str(self.root),
                    "XDG_DATA_HOME": str(self.root / "data"), "XDG_STATE_HOME": str(self.root / "state")}
        for name in ("MARSHMALLOW_SHELL_DIR", "MARSHMALLOW_COMPOSITOR_BIN", "MARSHMALLOW_DAEMON"):
            self.env.pop(name, None)

    def tool(self, name, body="exit 0\n"):
        path = self.tools / name
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(0o755)
        return path

    def launch(self, *args, launcher=None):
        return subprocess.run([shutil.which("sh"), str(launcher or STANDALONE / "marshmallow-session.sh"),
                               *args], env=self.env, capture_output=True, text=True, timeout=10)

    def command(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        line = next(line for line in result.stdout.splitlines() if line.startswith("command:"))
        return shlex.split(line[len("command:"):])

    def test_dry_run_modes_and_transform_without_xwayland(self):
        self.tool("xwayland-satellite")
        for flags, backend in (((), "winit"), (("--nested",), "winit"), (("--native",), "headless"),
                               (("--native", "--allow-active-takeover", "--transform", "90", "--no-xwayland"), "headless")):
            with self.subTest(flags=flags):
                command = self.command(self.launch(*flags, "--dry-run"))
                self.assertEqual(command[command.index("--backend") + 1], backend)
                self.assertEqual("--no-autostart" in command, backend == "winit")
                self.assertEqual("--xwayland-satellite" in command, "--no-xwayland" not in flags)
                if "--transform" in flags:
                    self.assertEqual(command[command.index("--transform") + 1], "90")
                    self.assertIn("--allow-active-takeover", command)
                spawn = command[command.index("--spawn") + 1]
                if "--native" in flags:
                    self.assertIn("dbus-update-activation-environment --systemd WAYLAND_DISPLAY", spawn)
                    self.assertIn("XDG_SESSION_TYPE DISPLAY", spawn)
                    self.assertIn("systemctl --user import-environment WAYLAND_DISPLAY", spawn)
                else:
                    self.assertNotIn("dbus-update-activation-environment", spawn)
                    self.assertNotIn("systemctl --user import-environment", spawn)
                self.assertIn("--run", spawn)
        self.assertFalse((self.root / "state").exists(), "dry-run must not create logs")

    def test_xwayland_state_in_dry_run(self):
        for installed, flags, state in ((False, (), "missing"), (False, ("--no-xwayland",), "off"),
                                        (True, (), "on"), (True, ("--no-xwayland",), "off")):
            with self.subTest(installed=installed, flags=flags):
                if installed:
                    self.tool("xwayland-satellite")
                result = self.launch("--nested", *flags, "--dry-run")
                command = self.command(result)
                self.assertIn("xwayland=" + state, result.stdout.splitlines())
                self.assertEqual("--xwayland-satellite" in command, state == "on")
                self.assertNotIn("X11-only", result.stderr, "dry-run only reports the state")

    def test_missing_xwayland_is_logged_and_handed_to_the_shell(self):
        (self.tools / "sh").symlink_to(shutil.which("sh"))
        shell = self.root / "shell"
        shell.mkdir()
        child = self.root / "child-env"
        (shell / "start.sh").write_text('printf "%s\\n" "${MARSHMALLOW_XWAYLAND_MISSING-unset}" > '
                                        + shlex.quote(str(child)) + '\n')
        self.env.update(MARSHMALLOW_SHELL_DIR=str(shell), MARSHMALLOW_XWAYLAND_MISSING="stale")
        self.tool("marshmallow-compositor", '''while [ "$#" -gt 0 ]; do
    if [ "$1" = --spawn ]; then
        shift
        exec sh -c "$1"
    fi
    shift
done
exit 2
''')
        for name in ("dbus-update-activation-environment", "systemctl"):
            self.tool(name)
        warning = "xwayland-satellite not found; X11-only apps will not open"
        log = self.root / "state/marshmallow/compositor.log"
        for installed, flags, expected in ((False, ("--nested",), "1"), (False, ("--nested", "--no-xwayland"), "unset"),
                                           (False, ("--native",), "1"), (True, ("--nested",), "unset")):
            with self.subTest(installed=installed, flags=flags):
                if installed:
                    self.tool("xwayland-satellite")
                child.unlink(missing_ok=True)
                result = self.launch(*flags)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(child.read_text().strip(), expected)
                if "--native" in flags:
                    # The native session logs to a file; the warning goes there.
                    self.assertIn(warning, log.read_text())
                    self.assertNotIn(warning, result.stderr)
                else:
                    self.assertEqual(warning in result.stderr, expected == "1")

    def test_cursor_environment_default_and_propagation(self):
        script = (STANDALONE / "marshmallow-session.sh").read_text(encoding="utf-8")
        self.assertIn('XCURSOR_SIZE="${XCURSOR_SIZE:-24}"', script)
        self.assertIn("export XCURSOR_SIZE", script)
        for case, size, theme in (("default", None, None), ("custom", "32", "Adwaita")):
            with self.subTest(case=case):
                self.env.pop("XCURSOR_SIZE", None)
                self.env.pop("XCURSOR_THEME", None)
                if size:
                    self.env["XCURSOR_SIZE"] = size
                    self.env["XCURSOR_THEME"] = theme
                command = self.command(self.launch("--native", "--no-xwayland", "--dry-run"))
                spawn = command[command.index("--spawn") + 1]
                dbus, systemd = spawn.split("systemctl --user import-environment", 1)
                names = "XCURSOR_SIZE XCURSOR_THEME" if theme else "XCURSOR_SIZE"
                self.assertIn("dbus-update-activation-environment --systemd", dbus)
                self.assertIn("DISPLAY %s >/dev/null" % names, dbus)
                self.assertIn("DISPLAY %s >/dev/null" % names, systemd)
                self.assertEqual("XCURSOR_THEME" in spawn, bool(theme))

    def test_spawn_keeps_nested_activation_local(self):
        # Execute the real launcher and its --spawn command. Only the
        # compositor/socket and global activation tools are test doubles.
        (self.tools / "sh").symlink_to(shutil.which("sh"))
        shell = self.root / "shell ' quoted"
        shell.mkdir()
        child = self.root / "child-env"
        activation = self.root / "activation-env"
        (shell / "start.sh").write_text(
            'printf "%s\\n" "$WAYLAND_DISPLAY" "$DISPLAY" "$XDG_CURRENT_DESKTOP" '
            '"$XDG_SESSION_DESKTOP" "$XDG_SESSION_TYPE" "$XCURSOR_SIZE" "$XCURSOR_THEME" "$1" '
            '> ' + shlex.quote(str(child)) + '\n')
        self.env.update(MARSHMALLOW_SHELL_DIR=str(shell), WAYLAND_DISPLAY="host-wayland",
                        DISPLAY=":0", XCURSOR_SIZE="32", XCURSOR_THEME="Adwaita")
        self.tool("marshmallow-compositor", '''while [ "$#" -gt 0 ]; do
    if [ "$1" = --spawn ]; then
        shift
        export WAYLAND_DISPLAY=mallow-test DISPLAY=:99
        exec sh -c "$1"
    fi
    shift
done
exit 2
''')
        for tool in ("dbus-update-activation-environment", "systemctl"):
            self.tool(tool, 'printf "%s:%s:%s\\n" ' + shlex.quote(tool)
                      + ' "$WAYLAND_DISPLAY" "$*" >> ' + shlex.quote(str(activation)) + '\n')
        for flags in ((), ("--nested",), ("--native",)):
            with self.subTest(flags=flags):
                child.unlink(missing_ok=True)
                activation.unlink(missing_ok=True)
                result = self.launch(*flags, "--no-xwayland")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(child.read_text().splitlines(), [
                    "mallow-test", ":99", "marshmallow", "marshmallow", "wayland", "32", "Adwaita", "--run"])
                if "--native" in flags:
                    names = ("WAYLAND_DISPLAY XDG_CURRENT_DESKTOP XDG_SESSION_DESKTOP "
                             "XDG_SESSION_TYPE DISPLAY XCURSOR_SIZE XCURSOR_THEME")
                    self.assertEqual(activation.read_text().splitlines(), [
                        "dbus-update-activation-environment:mallow-test:--systemd " + names,
                        "systemctl:mallow-test:--user import-environment " + names])
                else:
                    self.assertFalse(activation.exists(), "nested launch must not replace the host activation environment")

    def test_native_catalog_inherits_flatpak_exports_without_reordering_xdg_roots(self):
        # Exercise both the actual login wrapper and its --spawn command, not
        # dry-run text. No display, D-Bus or systemd instance is contacted.
        (self.tools / "sh").symlink_to(shutil.which("sh"))
        shell = self.root / "shell"
        shell.mkdir()
        (shell / "start.sh").write_text('printf "%s" "${XDG_DATA_DIRS-unset}" > "$HOME/child"\n')
        self.env["MARSHMALLOW_SHELL_DIR"] = str(shell)
        self.tool("marshmallow-compositor", '''printf "%s" "${XDG_DATA_DIRS-unset}" > "$HOME/parent"
while [ "$#" -gt 0 ]; do
    if [ "$1" = --spawn ]; then shift; exec sh -c "$1"; fi
    shift
done
exit 2
''')
        for name in ("dbus-update-activation-environment", "systemctl"):
            self.tool(name, 'printf "%s\\n" "$@" >> "$HOME/imports"\n')

        data = self.root / "내 앱"
        own = data / "flatpak/exports/share"
        local = self.root / ".local/share/flatpak/exports/share"
        system = Path("/var/lib/flatpak/exports/share")
        suffix = ":" + str(system) if system.is_dir() else ""
        defaults = "/usr/local/share:/usr/share"

        def check(inherited, expected, *, mode="--native", home=data):
            with self.subTest(inherited=inherited, mode=mode, data=home):
                if home is None:
                    self.env.pop("XDG_DATA_HOME", None)
                else:
                    self.env["XDG_DATA_HOME"] = str(home)
                if inherited is None:
                    self.env.pop("XDG_DATA_DIRS", None)
                else:
                    self.env["XDG_DATA_DIRS"] = inherited
                for name in ("parent", "child", "imports"):
                    (self.root / name).unlink(missing_ok=True)
                result = self.launch(mode, "--no-xwayland")
                self.assertEqual(result.returncode, 0, result.stderr)
                for name in ("parent", "child"):
                    self.assertEqual((self.root / name).read_text(), expected, name)
                imports = self.root / "imports"
                if imports.exists():
                    self.assertNotIn("XDG_DATA_DIRS", imports.read_text())

        check(None, defaults + suffix if suffix else "unset")
        check("", defaults + suffix if suffix else "")
        own.mkdir(parents=True)
        local.mkdir(parents=True)
        for inherited in (None, ""):
            check(inherited, f"{defaults}:{own}:{local}{suffix}")
        check("/first share:/second", f"/first share:/second:{own}:{local}{suffix}")
        check(f"/first:{local}/:/last", f"/first:{local}/:/last:{own}{suffix}")
        check("/first", f"/first:{local}{suffix}", home=None)
        invalid = self.root / "not:one-root"
        (invalid / "flatpak/exports/share").mkdir(parents=True)
        check("/first", f"/first:{local}{suffix}", home=invalid)
        check(None, "unset", mode="--nested")
        check("/first", "/first", mode="--nested")

    def test_native_wayland_only_spawn_retires_stale_x11_activation(self):
        (self.tools / "sh").symlink_to(shutil.which("sh"))
        shell = self.root / "shell"
        shell.mkdir()
        (shell / "start.sh").write_text(
            'printf "%s\\n" "$WAYLAND_DISPLAY" "${DISPLAY-unset}" "${XAUTHORITY-unset}" > "$HOME/child"\n')
        self.env.update(MARSHMALLOW_SHELL_DIR=str(shell), XAUTHORITY="/old/Xauthority")
        self.tool("marshmallow-compositor", '''while [ "$#" -gt 0 ]; do
    if [ "$1" = --spawn ]; then
        shift
        export WAYLAND_DISPLAY=mallow-test
        unset DISPLAY
        exec /bin/sh -c "$1"
    fi
    shift
done
exit 2
''')
        # Stand in for per-user activation stores surviving a previous login.
        # Bare names only import existing variables; they never clear old ones.
        (self.root / "activation.py").write_text('''import json, os, pathlib, sys
store = pathlib.Path(os.environ["HOME"]) / pathlib.Path(sys.argv[1]).name
data = json.loads(store.read_text()) if store.exists() else {
    "DISPLAY": ":42", "XAUTHORITY": "/old/Xauthority"}
for arg in sys.argv[2:]:
    key, sep, value = arg.partition("=")
    if key not in ("DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY"):
        continue
    if "unset-environment" in sys.argv[2:]:
        data.pop(key, None)
    elif sep or key in os.environ:
        data[key] = value if sep else os.environ[key]
store.write_text(json.dumps(data))
''')
        tools = ("dbus-update-activation-environment", "systemctl")
        for name in tools:
            self.tool(name, 'exec ' + shlex.quote(sys.executable) + ' -B "$HOME/activation.py" "$0" "$@"\n')
        result = self.launch("--nested", "--no-xwayland")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(any((self.root / name).exists() for name in tools))
        result = self.launch("--native", "--no-xwayland")
        self.assertEqual(result.returncode, 0, result.stderr)
        for name in tools:
            with self.subTest(provider=name):
                env = json.loads((self.root / name).read_text())
                self.assertEqual(env["WAYLAND_DISPLAY"], "mallow-test")
                if name == "systemctl":
                    self.assertNotIn("DISPLAY", env)
                    self.assertNotIn("XAUTHORITY", env)
                else:
                    self.assertEqual(env["DISPLAY"], "")
                    self.assertEqual(env["XAUTHORITY"], "")
        self.assertEqual((self.root / "child").read_text().splitlines(), ["mallow-test", "unset", "unset"])

    def test_launcher_script_is_valid_posix_sh(self):
        subprocess.run([shutil.which("sh"), "-n", str(STANDALONE / "marshmallow-session.sh")], check=True)

    def test_managed_launch_scopes_session_prompt_to_selected_shell(self):
        # Stop before the startup guard; no Wayland, system bus or device access.
        for tool in ("marshmallow-compositor", "marshmallow-daemon", "qs", "busctl"):
            self.tool(tool)
        self.tool("python3", 'printf "%s\\n" "$MARSHMALLOW_SHELL_DIR" "$4"\n')
        self.env["MARSHMALLOW_SHELL_DIR"] = str(self.root / "not installed")
        result = self.launch("--native", "--no-xwayland")
        self.assertEqual(result.returncode, 0, result.stderr)
        directory, mode = result.stdout.splitlines()
        self.assertEqual(Path(directory).resolve(), STANDALONE.parent)
        self.assertEqual(mode, "--managed")

    def test_installed_launcher_uses_latest_bundle_then_override(self):
        installed = self.root / "local/bin/marshmallow-session"
        installed.parent.mkdir(parents=True)
        shutil.copyfile(STANDALONE / "marshmallow-session.sh", installed)
        for timestamp, version in enumerate(("20260101", "20261209"), start=1):
            start = self.root / "data/marshmallow-standalone" / version / "companion-shell/start.sh"
            start.parent.mkdir(parents=True)
            start.write_text("#!/bin/sh\nexit 0\n")
            os.utime(start.parents[1], (timestamp, timestamp))
        command = self.command(self.launch("--nested", "--dry-run", launcher=installed))
        self.assertIn("20261209/companion-shell/start.sh", command[-1])
        override = self.root / "custom shell"
        override.mkdir()
        (override / "start.sh").write_text("#!/bin/sh\nexit 0\n")
        self.env["MARSHMALLOW_SHELL_DIR"] = str(override)
        command = self.command(self.launch("--nested", "--dry-run", launcher=installed))
        self.assertIn(str(override / "start.sh"), command[-1])

    def test_check_reports_missing_core_without_starting_compositor(self):
        result = self.launch("--check")
        self.assertEqual(result.returncode, 1)
        for tool in ("marshmallow-compositor", "marshmallow-daemon", "qs", "python3", "busctl",
                     "xwayland-satellite", "xdg-desktop-portal-wlr", "wlr-randr", "grim", "slurp",
                     "gammastep", "wlsunset"):
            self.assertIn(tool, result.stdout + result.stderr)
        self.assertIn("optional: xwayland-satellite: missing (X11-only apps will not open", result.stdout)
        marker = self.root / "started"
        self.tool("marshmallow-compositor", ': > "$HOME/started"\n')
        for name in ("marshmallow-daemon", "qs", "python3", "busctl"):
            self.tool(name)
        result = self.launch("--check")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(marker.exists())

    def native_check_launcher(self):
        # Redirect only the device directory. Character devices stand in for DRM
        # nodes so the launcher can inspect their metadata without opening a GPU.
        dri = self.root / "dri"
        dri.mkdir()
        for name in ("card1", "renderD129"):
            (dri / name).symlink_to("/dev/null")
        launcher = self.root / "marshmallow-session"
        source = (STANDALONE / "marshmallow-session.sh").read_text()
        launcher.write_text(source.replace("/dev/dri/", '"$HOME"/dri/'))
        self.env.pop("LIBSEAT_BACKEND", None)
        self.env.update(MARSHMALLOW_SHELL_DIR=str(STANDALONE.parent),
                        SEATD_SOCK=str(self.root / "seatd.sock"))
        (self.tools / "python3").symlink_to(sys.executable)
        for name in ("marshmallow-daemon", "qs"):
            self.tool(name)
        self.tool("marshmallow-compositor", ': > "$HOME/started"\n')
        self.tool("busctl", "exit 1\n")
        return launcher

    def test_native_check_needs_each_drm_node_and_the_selected_shells_guard(self):
        launcher = self.native_check_launcher()
        with socket.socket(socket.AF_UNIX) as seatd:
            seatd.bind(self.env["SEATD_SOCK"])
            seatd.listen()
            ready = self.launch("--native", "--check", launcher=launcher)
            self.assertEqual(ready.returncode, 0, ready.stdout + ready.stderr)
            for node, pattern in (("card1", "card*"), ("renderD129", "renderD*")):
                with self.subTest(missing=node):
                    path = self.root / "dri" / node
                    path.unlink()
                    result = self.launch("--native", "--check", launcher=launcher)
                    path.symlink_to("/dev/null")
                    self.assertEqual(result.returncode, 1, result.stdout)
                    self.assertIn(f"{pattern}: missing", result.stdout)

            (self.root / "start.sh").write_text("exit 0\n")
            self.env["MARSHMALLOW_SHELL_DIR"] = str(self.root)
            result = self.launch("--native", "--check", launcher=launcher)
            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertIn("compositor_start_guard.py", result.stdout)
        self.assertFalse((self.root / "started").exists())

    def test_only_native_check_requires_seat_access_and_recovery(self):
        launcher = self.native_check_launcher()
        Path(self.env["SEATD_SOCK"]).touch()  # A regular file cannot broker devices.
        missing = self.launch("--native", "--check", launcher=launcher)
        self.assertEqual(missing.returncode, 1, missing.stdout)
        self.assertIn("seatd/logind", missing.stdout)
        (self.root / "start.sh").write_text("exit 0\n")
        self.env["MARSHMALLOW_SHELL_DIR"] = str(self.root)
        (self.root / "dri").rename(self.root / "unavailable")
        nested = self.launch("--nested", "--check", launcher=launcher)
        self.assertEqual(nested.returncode, 0, nested.stdout + nested.stderr)
        self.assertNotIn("seatd/logind", nested.stdout)
        self.assertFalse((self.root / "started").exists())

    def test_native_check_rejects_a_stale_seatd_socket(self):
        launcher = self.native_check_launcher()
        with socket.socket(socket.AF_UNIX) as seatd:
            seatd.bind(self.env["SEATD_SOCK"])
        result = self.launch("--native", "--check", launcher=launcher)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("seatd/logind: missing", result.stdout)

    def test_native_check_accepts_logind_only_with_an_active_seat(self):
        launcher = self.native_check_launcher()
        seat = '(so) "seat0" "/org/freedesktop/login1/seat/seat0"'
        for active, assigned, expected in (("true", seat, 0), ("false", seat, 1), ("true", '(so) "" "/"', 1)):
            with self.subTest(active=active, assigned=assigned):
                self.tool("busctl", f"echo 'b {active}'\necho '{assigned}'\n")
                result = self.launch("--native", "--check", launcher=launcher)
                self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
                self.assertIn("logind", result.stdout)

    def test_check_dry_run_and_launch_agree_on_bundled_binaries_and_override(self):
        shell_dir = self.root / "local shell"
        shell_dir.mkdir()
        (shell_dir / "start.sh").write_text("exit 0\n")
        bindir = shell_dir / "bin"
        bindir.mkdir()
        daemon = self.tool(bindir / "marshmallow-daemon")
        trace = 'printf "%s\\n" "$0" "$MARSHMALLOW_COMPOSITOR_BIN" "$MARSHMALLOW_DAEMON" "$@"\n'
        bundled = self.tool(bindir / "marshmallow-compositor", trace)
        override = self.tool("custom compositor", trace)
        self.env["MARSHMALLOW_SHELL_DIR"] = str(shell_dir)
        self.tool("marshmallow-compositor", "exit 42\n")
        for name in ("qs", "python3", "busctl"):
            self.tool(name)
        for selected in (bundled, override):
            with self.subTest(selected=selected):
                if selected == override:
                    self.env["MARSHMALLOW_COMPOSITOR_BIN"] = str(override)
                check = self.launch("--nested", "--check")
                self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
                self.assertIn(f"required: marshmallow-compositor: {selected}", check.stdout.splitlines())
                self.assertIn(str(daemon), check.stdout)
                command = self.command(self.launch("--nested", "--dry-run"))
                self.assertEqual(command[0], str(selected))
                launched = self.launch("--nested")
                self.assertEqual(launched.returncode, 0, launched.stderr)
                self.assertEqual(launched.stdout.splitlines(), [str(selected), str(selected), str(daemon), *command[1:]])

    def test_native_logs_rotate_but_nested_stderr_stays_on_terminal(self):
        # Exercise direct log rotation for a custom, unmanaged shell without Python.
        (self.root / "start.sh").write_text("exit 0\n")
        self.env["MARSHMALLOW_SHELL_DIR"] = str(self.root)
        self.tool("marshmallow-compositor", "echo compositor-output\necho compositor-error >&2\n")
        log = self.root / "state/marshmallow/compositor.log"
        log.parent.mkdir(parents=True)
        log.write_text("old-log\n")
        result = self.launch("--native")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(log.with_suffix(".log.prev").read_text(), "old-log\n")
        self.assertIn("compositor-error", log.read_text())
        result = self.launch("--nested")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("compositor-error", result.stderr)
        explicit = self.root / "explicit.log"
        result = self.launch("--nested", "--log", str(explicit))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("compositor-error", explicit.read_text())


# Output control for the marshmallow backend moved to `marshmallow-daemon --outputctl`:
# companion-shell/standalone/rust/src/output_control_tests.rs (marshmallow_backend_*).


class MarshmallowNightLightTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node is unavailable")
    def test_wlroots_helpers_are_selected_for_marshmallow(self):
        script = """
const assert = require('node:assert/strict');
const logic = require('./tests/qml_js_loader')('standalone/NightLightLogic.js');
assert.ok(logic.compositors.includes('marshmallow'));
assert.equal(logic.chooseBackend('marshmallow', {gammastep: true, wlsunset: true}, true).backend, 'gammastep');
assert.equal(logic.chooseBackend('marshmallow', {wlsunset: true}, true).backend, 'wlsunset');
assert.equal(logic.chooseBackend('marshmallow', {}, true).supported, false);
"""
        result = subprocess.run([shutil.which("node"), "-e", script], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
