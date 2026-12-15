#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Opt-in nested Super+E smoke test. No login, physical input or hardware claims."""
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

from folder_nested_input import start_display
from folder_nested_profile import check_receipt, configure_manager
from folder_nested_window import validate

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import laptop
import touch_session as session

SOCKET = "mm-folder"
APP_ID = "org.marshmallow.files"


def build_env(work, tools):
    # Neither host desktop files nor a caller's display, bus or activation token.
    env = dict(PATH=str(tools), LANG="C.UTF-8", DBUS_SESSION_BUS_ADDRESS=f"unix:path={work}/bus",
               DBUS_SYSTEM_BUS_ADDRESS="disabled:", NO_AT_BRIDGE="1", LIBGL_ALWAYS_SOFTWARE="1",
               QT_QPA_PLATFORM="wayland", QT_QUICK_BACKEND="software", XDG_SESSION_TYPE="wayland",
               XDG_CURRENT_DESKTOP="marshmallow", XDG_SESSION_DESKTOP="marshmallow",
               MARSHMALLOW_STANDALONE="1", MARSHMALLOW_COMPOSITOR="marshmallow")
    for key, name in (("HOME", "홈 폴더 #100%"), ("XDG_RUNTIME_DIR", "runtime"),
                      ("XDG_DATA_HOME", "data"), ("XDG_DATA_DIRS", "shared"),
                      ("XDG_CONFIG_HOME", "config"), ("XDG_CONFIG_DIRS", "defaults"),
                      ("XDG_CACHE_HOME", "cache"), ("XDG_STATE_HOME", "state")):
        (work / name).mkdir(mode=0o700)
        env[key] = str(work / name)
    return env


def check_files_argv(work, env):
    record = work / "files.argv"
    expected = b"-E\0-s\0-B\0-m\0apps.native\0files\0--\0" + os.fsencode(env["HOME"]) + b"\0"
    if not record.is_file() or record.read_bytes() != expected:
        raise ValueError("expected one bundled Files invocation with the exact HOME argument")


def prepare(work, paths, configured):
    tools = work / "bin"
    tools.mkdir()
    env = build_env(work, tools)
    for name in ("qs", "sh", "gio", "busctl"):
        (tools / name).symlink_to(paths[name])
    # Preserve the invoking venv and witness the actual Files argv in both routes.
    python = tools / "python3"
    python.write_text(
        '#!/bin/sh\nset -e\n'
        'if [ "${4-}" = -m ] && [ "${5-}" = apps.native ] && [ "${6-}" = files ]; then\n'
        f"    printf '%s\\0' \"$@\" >> {shlex.quote(str(work / 'files.argv'))}\n"
        f'fi\nexec {shlex.quote(sys.executable)} "$@"\n')
    python.chmod(0o700)
    layout = session.Layout(Path(env["XDG_DATA_HOME"]), Path(env["XDG_CONFIG_HOME"]), standalone=True)
    layout.session_bin_dir = work / "stage"
    layout.session_bin_dir.mkdir()
    for name in laptop.PROGRAMS:
        shutil.copy2(paths[name], layout.session_bin_dir / name)
    layout.bundle.parent.mkdir(parents=True)
    layout.menu_choice = False
    config = work / "compositor.toml"
    with patch.dict(os.environ, env, clear=True), patch.object(laptop, "INSTALLED", layout.bundle):
        session.copy_payload(session.sources(layout, set())["bundle"], layout.bundle)
        config.write_bytes(laptop.starter())
    shell = layout.bundle / "companion-shell"
    env.update(MARSHMALLOW_SHELL_DIR=str(shell), MARSHMALLOW_COMPOSITOR_BIN=str(shell / "bin/marshmallow-compositor"),
               MARSHMALLOW_DAEMON=str(shell / "bin/marshmallow-daemon"))
    if configured:
        configure_manager(work, env, layout.bundle)
    return env, config, shell / "shell.qml"


@contextmanager
def running(work, env, *argv):
    with subprocess.Popen(argv, env=env, cwd=work, stdin=subprocess.DEVNULL) as proc:
        try:
            yield proc
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()


def scenario(work, paths, configured):
    env, config, shell = prepare(work, paths, configured)
    compositor = env["MARSHMALLOW_COMPOSITOR_BIN"]
    conf = work / "bus.conf"
    conf.write_text(f'<busconfig><type>session</type><listen>{env["DBUS_SESSION_BUS_ADDRESS"]}</listen>'
                    '<policy context="default"><allow own="*"/><allow send_destination="*"/>'
                    '<allow receive_sender="*"/></policy></busconfig>')

    with ExitStack() as stack:
        processes = []

        def start(environment, *args):
            proc = stack.enter_context(running(work, environment, *args))
            processes.append(proc)
            return proc

        def wait(label, probe):
            end = time.monotonic() + 20
            while time.monotonic() < end:
                for proc in processes:
                    if proc.poll() is not None:
                        raise RuntimeError(f"{proc.args[0]} exited ({proc.returncode}) before {label}")
                result = probe()
                if result:
                    return result
                time.sleep(.1)
            raise RuntimeError(f"timeout: {label}")

        def ready():
            reply = subprocess.run(["qs", "ipc", "--path", shell, "show"], cwd=work, env=env,
                                   timeout=5, capture_output=True, text=True)
            return reply.returncode == 0 and any(line.split()[:2] == ["target", "marshmallow"]
                                                 for line in reply.stdout.splitlines())

        def child_state(proc):
            code = proc.poll()
            return "running" if code is None else f"exit({code})"

        def snapshot(stage):
            result = {}
            for key in ("status", "windows"):
                try:
                    result[key] = json.loads(subprocess.check_output(
                        [compositor, "msg", key], cwd=work, env=env, timeout=5))
                except (OSError, subprocess.SubprocessError, ValueError) as error:
                    # Capture liveness before teardown. Never replay the chord or a failed probe.
                    raise RuntimeError(
                        f"route={route} stage={stage} key_sent={key_sent} msg {key}: "
                        f"dbus={child_state(bus)} compositor={child_state(nested)} "
                        f"qs={child_state(qs)}: {error}") from error
            status = result["status"]
            if status["socket"] != SOCKET or status["backend"] != "winit":
                raise ValueError("not the expected nested compositor")
            return result

        route = "configured" if configured else "fallback"
        key_sent = "no"
        bus = start(env, paths["dbus-daemon"], "--nofork", "--config-file=" + str(conf))
        wait("private D-Bus", (work / "bus").is_socket)
        display = stack.enter_context(start_display())
        nested = start({**env, **display.environment}, compositor, "--backend", "winit", "--no-autostart",
                       "--socket", SOCKET, "--config", config, "--size", "1280x800")
        wait("nested Wayland", (Path(env["XDG_RUNTIME_DIR"]) / SOCKET).is_socket)
        env["WAYLAND_DISPLAY"] = SOCKET
        qs = start(env, "qs", "--path", shell)
        wait("packaged shell IPC", ready)
        before = snapshot("before")
        if before["windows"]["windows"] != [] or before["status"]["locked"] is not False:
            raise ValueError("expected a clean, unlocked session before Super+E")
        display.send_super_e(nested)
        key_sent = "yes"

        def focused():
            sample = snapshot("focus")
            return sample if sample["status"]["focused_app_id"] == APP_ID else None

        after = wait("Files focus", focused)
        time.sleep(1)
        row = validate(before, after, wait("settled session", lambda: snapshot("settled")), APP_ID)
        check_files_argv(work, env)
        check_receipt(work, env, configured=configured)
        print("PASS", route, row["app_id"], row["width"], row["height"])


def main():
    if os.geteuid() == 0:
        raise ValueError("run as an unprivileged user")
    paths = {name: shutil.which(name) for name in
             ("Xvfb", "xdotool", "xauth", "qs", "sh", "gio", "dbus-daemon", "busctl")}
    paths["marshmallow-compositor"] = os.environ.get("MARSHMALLOW_COMPOSITOR_BIN") or ROOT / "compositor/target/debug/marshmallow-compositor"
    paths["marshmallow-daemon"] = os.environ.get("MARSHMALLOW_DAEMON") or ROOT / "companion-shell/standalone/rust/target/debug/marshmallow-daemon"
    missing = [name for name, path in paths.items() if not path or not Path(path).is_file() or not os.access(path, os.X_OK)]
    if missing:
        raise ValueError("missing executables: " + ", ".join(missing))
    paths = {name: Path(path).absolute() for name, path in paths.items()}
    subprocess.run([sys.executable, "-E", "-s", "-B", "-c", "import PySide6.QtQuick"], check=True, timeout=10)
    for configured in (False, True):
        with tempfile.TemporaryDirectory(prefix="mm-folder-", dir="/tmp") as tmp:
            scenario(Path(tmp), paths, configured)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(f"nested Super+E failed: {error}")
