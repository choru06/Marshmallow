# SPDX-License-Identifier: MIT
"""Run the installed private login. No seat, host display, or inherited bus."""
import json
import os
from pathlib import Path
import shlex
import signal
import socket
import subprocess
import sys
import time

import candidate_files


DISPLAY = "wayland-dock"
LIMIT = 75
SILENT = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def prepare(home, bundle):
    shell = bundle / "companion-shell"
    # Use the installed generator, not the checkout. Keep its real login.sh,
    # shell.sh, session supervisor, startup guard and shell entry point intact.
    subprocess.run([sys.executable, "-B", shell / "standalone/session_profile.py",
                    "marshmallow", "--output", home / "profile", "--session-bus", "private"],
                   cwd=home, env=dict(HOME=str(home), PATH=os.defpath, LANG="C.UTF-8"),
                   timeout=15, check=True, **SILENT)
    tools = home / "bin"
    tools.mkdir(exist_ok=True)
    wrapper = tools / "marshmallow-compositor"
    # Preserve the profile's shell spawn. Discard all seat/input/GPU flags
    # and add an independent observer to the very same headless compositor.
    probe = shlex.join([sys.executable, "-B", str(Path(__file__).resolve()), str(bundle)])
    with wrapper.open("x") as stream:
        stream.write("""#!/bin/sh
set -eu
compositor=""" + shlex.quote(str(shell / "bin/marshmallow-compositor")) + """
if [ "$1" = msg ]; then exec "$compositor" "$@"; fi
while [ "$1" != --spawn ]; do shift; done
[ "$2" = "$HOME/profile/shell.sh" ]
exec "$compositor" --backend headless --no-autostart --socket """ + DISPLAY
                     + " --exit-after " + str(LIMIT) + ' --spawn "$2" --spawn '
                     + shlex.quote(probe) + "\n")
    wrapper.chmod(0o700)


def environment(home, runtime):
    # No settings, D-Bus services or installed desktop entries from the host.
    return dict(HOME=str(home), PATH=f"{home}/bin:/usr/bin:/bin", LANG="C.UTF-8",
                XDG_DATA_HOME=str(home / "data"), XDG_DATA_DIRS=str(home / "share"),
                XDG_RUNTIME_DIR=str(runtime), XDG_CONFIG_DIRS=str(home / "defaults"),
                XDG_CACHE_HOME=str(home / "cache"), XDG_STATE_HOME=str(home / "state"),
                QT_QPA_PLATFORM="wayland", QT_QUICK_BACKEND="software",
                LIBGL_ALWAYS_SOFTWARE="1", DBUS_SYSTEM_BUS_ADDRESS="disabled:",
                NO_AT_BRIDGE="1", GIO_USE_VFS="local", BROWSER="/bin/false",
                PYTHONDONTWRITEBYTECODE="1")


def check_shell(shell):
    end = time.monotonic() + 18
    while time.monotonic() < end:
        reply = subprocess.run(["qs", "ipc", "--path", shell / "shell.qml",
                                "call", "marshmallow", "lockState"],
                               stdin=subprocess.DEVNULL, capture_output=True, timeout=4)
        if reply.returncode == 0 and reply.stdout.strip() in (b"unlocked", b"unavailable"):
            break
        time.sleep(.15)
    else:
        raise AssertionError("installed shell IPC unavailable")
    result = subprocess.run([shell / "bin/marshmallow-compositor", "msg", "--socket",
                             DISPLAY, "status"], check=True, timeout=4,
                            stdin=subprocess.DEVNULL, capture_output=True)
    status = json.loads(result.stdout)
    if not (status["ok"] is True and status["socket"] == DISPLAY
            and status["backend"] == "headless" and status["locked"] is False):
        raise AssertionError("wrong compositor")


def observe(bundle):
    home = Path.home()
    runtime = Path(os.environ["XDG_RUNTIME_DIR"])
    shell = bundle / "companion-shell"
    bus = os.environ.pop("MARSHMALLOW_PRIVATE_STARTUP_BUS", None)
    if not (bus and bus == os.environ["DBUS_SESSION_BUS_ADDRESS"]
            and os.environ["MARSHMALLOW_STANDALONE"] == "1"
            and os.environ["MARSHMALLOW_COMPOSITOR"] == "marshmallow"
            and os.environ["WAYLAND_DISPLAY"] == DISPLAY and (runtime / DISPLAY).is_socket()
            and "DISPLAY" not in os.environ and "WAYLAND_SOCKET" not in os.environ
            and Path(os.environ["XDG_CONFIG_HOME"]) == home / "profile/config"
            and Path(os.environ["MARSHMALLOW_DAEMON"]) == shell / "bin/marshmallow-daemon"
            and Path(os.environ["MARSHMALLOW_SESSION_CONTROL"]).parent.parent == runtime):
        raise AssertionError("unexpected private session")
    (runtime / "private").touch(exist_ok=False)
    check_shell(shell)
    (runtime / "shell").touch(exist_ok=False)
    if runtime.name == "initial":
        import candidate_launch
        candidate_launch.run(home, bundle)
        (runtime / "refocused").touch(exist_ok=False)

    def mark(step):
        if step not in candidate_files.STAGES:
            raise AssertionError("unknown Files stage")
        (runtime / step).touch(exist_ok=False)

    candidate_files.run(home, bundle, mark)
    (runtime / "files").touch(exist_ok=False)
    check_shell(shell)
    (runtime / "finished").touch(exist_ok=False)


def logout(runtime):
    # Only the supervisor endpoint created inside this login's fresh runtime.
    control, = runtime.glob("mm-session-*/control")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(3)
        client.connect(str(control))
        client.sendall(b"logout\n")
        if client.makefile("rb").readline(32) != b"accepted\n":
            raise AssertionError("private logout refused")


class MissingWitness(Exception):
    """Only a fixed stage label, never the contents of a receipt."""


def require_witnesses(runtime, recovered):
    stages = ["private", "shell"] + ([] if recovered else ["refocused"])
    for step in (*stages, *candidate_files.STAGES, "files", "finished"):
        if not (runtime / step).is_file():
            raise MissingWitness(step)
    if (runtime / "failed").exists():
        raise MissingWitness("observer")


def login(home, *, recovered):
    runtime = home / ("recovered" if recovered else "initial")
    runtime.mkdir(mode=0o700)
    env = environment(home, runtime)
    with subprocess.Popen([home / "profile/login.sh"], env=env, cwd=home,
                          start_new_session=True, **SILENT) as session:
        try:
            deadline = time.monotonic() + LIMIT + 5
            while (session.poll() is None and time.monotonic() < deadline
                   and not (runtime / "finished").exists() and not (runtime / "failed").exists()):
                time.sleep(.1)
            require_witnesses(runtime, recovered)
            logout(runtime)
            if session.wait(timeout=12):
                raise AssertionError("login did not close normally")
        finally:
            if session.poll() is None:
                # The process group was created exclusively for this fixture.
                try:
                    os.killpg(session.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
    if (home / "candidate-file-events").read_bytes() != b"chosen\ndefault\n" * (2 if recovered else 1):
        raise MissingWitness("delivery count")


if __name__ == "__main__":
    try:
        observe(Path(sys.argv[1]))
    except Exception:
        (Path(os.environ["XDG_RUNTIME_DIR"]) / "failed").touch()
        sys.exit(1)
