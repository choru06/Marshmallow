# SPDX-License-Identifier: MIT
"""Exercise the installed native shell supervisor on private Wayland outputs only.

The native launcher is inspected in dry-run mode, never executed against a
seat. Run its managed guards around winit (private Xvfb) or CPU headless.
A generated profile deliberately disables the very restarts under test.
"""
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import re
import select
import shlex
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time

from folder_nested import ROOT, prepare, running
from folder_nested_input import start_display


SOCKET = "mm-recovery"

# Compositor update_focus logs the chosen target (not a delivery receipt).
# Non-terminal tracing_subscriber appends a Debug surface representation.
# Never print that representation, other child logs, or untrusted payloads.
_FOCUS = re.compile(
    rb"^\d{4}-\d\d-\d\dT[0-9:.]+Z DEBUG marshmallow_compositor::shell: "
    rb"keyboard focus target=(?:None|Some\((Window|Layer|Lock)\([^\n]*\)\))\n",
    re.MULTILINE,
)
_MAX_LOG_BYTES = 4 * 1024 * 1024


def _tools(work):
    for name in ("dirname", "tr", "timeout", "sed", "cat", "sha256sum"):
        (work / "bin" / name).symlink_to(shutil.which(name))


def _command(work, env, config, shell, display):
    standalone = shell.parent / "standalone"
    plan = subprocess.check_output(["sh", standalone / "marshmallow-session.sh",
                                    "--native", "--no-xwayland", "--dry-run"],
                                   cwd=work, env=env, text=True, timeout=5).splitlines()
    guard = standalone / "compositor_start_guard.py"
    start = standalone / "start.sh"
    if not {"session_control=--managed", f"recovery={guard}", f"SHELL_START={start}"}.issubset(plan):
        raise RuntimeError("installed launcher no longer uses managed startup")
    # Never evaluate the printed command. Do not import activation state,
    # autostart anything, attach input devices, or open a native output.
    args = [sys.executable, "-B", guard, "run", "--managed", "--log", work / "login.log", "--"]
    if display is not None:
        args.extend(["/usr/bin/env", *(f"{k}={v}" for k, v in display.environment.items())])
    return [*args, env["MARSHMALLOW_COMPOSITOR_BIN"], "--backend", "winit" if display else "headless",
            "--no-autostart", "--socket", SOCKET, "--config", config, "--exit-after", "120",
            "--spawn", shlex.join(["exec", "sh", str(start), "--run"])]


class _Child:
    def __init__(self, pid, fd):
        self.pid, self.fd = pid, fd

    def poll(self):
        return 1 if select.select([self.fd], [], [], 0)[0] else None


def _children(pid):
    # Compositor launches are owned by a reaper thread, not its main task.
    if not Path("/proc/thread-self/children").is_file():
        raise RuntimeError("requires Linux /proc task children")
    for file in Path(f"/proc/{pid}/task").glob("*/children"):
        try:
            yield from map(int, file.read_text().split())
        except (FileNotFoundError, ProcessLookupError):
            pass


def _socket_id(path):
    info = path.lstat()
    if not path.is_socket() or path.is_symlink() or info.st_uid != os.getuid():
        raise RuntimeError("not an owned socket")
    return info.st_dev, info.st_ino, info.st_ctime_ns


class _Login:
    def __init__(self, stack, work, env, shell, display):
        self.stack, self.work, self.env = stack, work, env
        self.shell, self.display = shell, display
        self.live = []
        self.pins = {}
        # Keep all accepted pidfds through guard teardown, including daemons
        # observed after that teardown callback itself was installed.
        self.handles = stack.enter_context(ExitStack()) if stack is not None else None
        self.daemons = set()

    def wait(self, label, probe, timeout=25):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            for name, process in self.live:
                if process.poll() is not None:
                    raise RuntimeError(f"{name} exited before {label}")
            result = probe()
            if result:
                return result
            time.sleep(.1)
        raise RuntimeError(f"timeout: {label}")

    def _pin(self, parent, program, args):
        # No global process searches or PID-based signals. Pin before checking
        # parentage, executable, exact arguments and inherited session identity.
        expected = [os.fsencode(arg) for arg in args]
        private = {os.fsencode(k + "=" + self.env[k]) for k in
                   ("XDG_RUNTIME_DIR", "MARSHMALLOW_SESSION_CONTROL") if k in self.env}
        matches = []
        for pid in set(_children(parent.pid)):
            proc = Path(f"/proc/{pid}")
            pending = None
            try:
                saved = self.pins.get(pid)
                if saved is None or saved.poll() is not None:
                    pending = os.pidfd_open(pid)
                    saved = _Child(pid, pending)
                if (proc.stat().st_uid == os.getuid() and (proc / "exe").samefile(program)
                        and (proc / "cmdline").read_bytes().split(b"\0")[1:-1] == expected
                        and f"PPid:\t{parent.pid}" in (proc / "status").read_text().splitlines()
                        and private.issubset((proc / "environ").read_bytes().split(b"\0"))
                        and saved.poll() is None and parent.poll() is None):
                    if pending is not None:
                        self.handles.callback(os.close, pending)
                        self.pins[pid] = saved
                        pending = None
                    matches.append(saved)
            except (FileNotFoundError, ProcessLookupError, PermissionError):
                continue
            finally:
                if pending is not None:
                    os.close(pending)
        if len(matches) > 1:
            raise RuntimeError("multiple matching descendants in private login")
        return matches[0] if matches else None

    def find(self, role):
        base = self.shell.parent
        if role == "fallback":
            return self._pin(self.guard, sys.executable,
                             ["-B", base / "standalone/recovery_ui.py", self.wayland])
        if role == "shell":
            wrapper = self._pin(self.guard, "/bin/sh", [base / "start.sh", "--run"])
            return wrapper and self._pin(wrapper, self.work / "bin/qs", ["--no-duplicate", "--path", self.shell])
        if role == "daemon":
            shell = self.find("shell")
            daemon = shell and self._pin(shell, self.env["MARSHMALLOW_DAEMON"],
                                         ["--interactive", "--devices", "--displays"])
            if daemon:
                self.daemons.add(daemon)
            return daemon
        raise ValueError("unsupported child role")

    def focus_trace(self):
        """Chronological, complete records only, from this headless login."""
        if self.display is not None:
            raise RuntimeError("focus trace requires a private headless login")
        with (self.work / "login.log").open("rb") as stream:
            data = stream.read(_MAX_LOG_BYTES + 1)
        if len(data) > _MAX_LOG_BYTES:
            raise RuntimeError("private focus log exceeds limit")
        return tuple((m[1] or b"none").decode("ascii").lower() for m in _FOCUS.finditer(data))

    def msg(self, verb):
        if verb not in ("status", "windows", "outputs"):
            raise ValueError("expected a read-only observation")
        try:
            result = subprocess.run([self.env["MARSHMALLOW_COMPOSITOR_BIN"], "msg", "--socket", SOCKET, verb],
                                    env=self.env, cwd=self.work, timeout=5, stdin=subprocess.DEVNULL,
                                    capture_output=True)
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"private compositor {verb} observation timed out") from None
        except OSError:
            raise RuntimeError(f"private compositor {verb} observation could not start") from None
        # The CLI owns its bounded read retry policy. Only relay its fixed
        # diagnostic, not arbitrary stderr, partial JSON, or its staged path.
        notice = f"marshmallow-compositor msg: {verb} reset before response; retrying once"
        if result.stderr.split(b"\n")[:-1].count(notice.encode("ascii")) == 1:
            print(notice, flush=True)
        if result.returncode != 0:
            raise RuntimeError(f"private compositor {verb} observation failed")
        try:
            reply = json.loads(result.stdout)
        except (ValueError, RecursionError):
            raise RuntimeError(f"invalid private compositor {verb} reply") from None
        if not isinstance(reply, dict):
            raise RuntimeError(f"invalid private compositor {verb} reply")
        return reply

    def check(self):
        if (any(proc.poll() is not None for _, proc in self.live)
                or self.identity != (_socket_id(self.wayland), _socket_id(self.control))
                or self.env != self.original):
            raise RuntimeError("managed login changed")
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(2)
            sock.connect(str(self.control))
            pid, uid, _ = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            if (pid, uid) != (self.supervisor.pid, os.getuid()):
                raise RuntimeError("wrong session supervisor")
            sock.sendall(b"status\n")
            with sock.makefile("rb") as stream:
                if stream.readline(32) != b"ready\n":
                    raise RuntimeError("managed login no longer ready")
        status = self.msg("status")
        if not (status["ok"] and status["socket"] == SOCKET and not status["locked"]
                and status["backend"] == ("winit" if self.display else "headless")):
            raise RuntimeError("unexpected compositor state")

    def crash(self, role, child):
        if role not in ("shell", "daemon"):
            raise ValueError("not a fault target")
        self.check()
        if child is None or self.find(role) is not child or child.poll() is not None:
            raise RuntimeError("stale or wrong fault target")
        signal.pidfd_send_signal(child.fd, signal.SIGKILL)

    def attach(self, args):
        self.supervisor = self.stack.enter_context(running(self.work, self.env, *args))
        self.live.append(("supervisor", self.supervisor))
        runtime = self.work / "runtime"
        self.wayland = runtime / SOCKET
        self.wait("private Wayland socket", self.wayland.is_socket)
        self.control, = runtime.glob("mm-session-*/control")
        self.identity = _socket_id(self.wayland), _socket_id(self.control)
        self.env.update(WAYLAND_DISPLAY=SOCKET, MARSHMALLOW_SESSION_CONTROL=str(self.control))
        self.original = self.env.copy()
        binary = self.env["MARSHMALLOW_COMPOSITOR_BIN"]
        self.compositor = self.wait("managed compositor", lambda: self._pin(
            self.supervisor, binary, args[args.index(binary)+1:]))
        self.live.append(("compositor", self.compositor))
        script = self.shell.parent / "standalone/session_start_guard.py"
        self.guard = self.wait("managed shell guard", lambda: self._pin(
            self.compositor, sys.executable, ["-B", script, "run", self.wayland]))
        self.live.append(("shell guard", self.guard))
        self.stack.callback(self._stop_guard)
        self.check()

    def _stop_guard(self):
        # Let the actual startup guard stop its active child (including a
        # recovery window) before the compositor and its private bus go away.
        for child in (self.guard, *self.daemons):
            if child.poll() is None:
                try:
                    signal.pidfd_send_signal(child.fd, signal.SIGTERM)
                except ProcessLookupError:
                    continue
                if not select.select([child.fd], [], [], 5)[0]:
                    raise RuntimeError("private child did not finish teardown")


@contextmanager
def login(*, headless=False, prepare_preview=None):
    if os.getuid() == 0 or os.getuid() != os.geteuid():
        raise RuntimeError("requires an unprivileged user")
    paths = {name: Path(shutil.which(name)).absolute() for name in ("qs", "sh", "gio", "busctl")}
    paths["marshmallow-compositor"] = ROOT / "compositor/target/debug/marshmallow-compositor"
    paths["marshmallow-daemon"] = ROOT / "companion-shell/standalone/rust/target/debug/marshmallow-daemon"
    with tempfile.TemporaryDirectory(prefix="mm-rec-", dir="/tmp") as tmp, ExitStack() as stack:
        work = Path(tmp).resolve()
        env, config, shell = prepare(work, paths, False)
        _tools(work)
        if headless:
            env["RUST_LOG"] = "warn,marshmallow_compositor=info,marshmallow_compositor::shell=debug"
            (work / "bin/wlr-randr").symlink_to(shutil.which("wlr-randr"))
        if prepare_preview is not None:
            if (not headless or shell.resolve() != shell or not shell.is_relative_to(work)
                    or not shell.is_file() or shell.stat().st_nlink != 1):
                raise RuntimeError("expected a fresh headless staging copy")
            prepare_preview(shell)
        conf = work / "bus.conf"
        conf.write_text(f'<busconfig><type>session</type><listen>{env["DBUS_SESSION_BUS_ADDRESS"]}</listen>'
                        '<auth>EXTERNAL</auth><policy context="default"><allow user="*"/><allow own="*"/>'
                        '<allow send_destination="*"/><allow receive_sender="*"/></policy></busconfig>')
        display = None if headless else stack.enter_context(start_display())
        session = _Login(stack, work, env, shell, display)
        bus = stack.enter_context(running(work, env, "/usr/bin/dbus-daemon", "--nofork",
                                          "--config-file=" + str(conf)))
        session.live.append(("bus", bus))
        session.wait("isolated bus", (work / "bus").is_socket)
        try:
            session.attach(_command(work, env, config, shell, display))
            try:
                yield session
            finally:
                if headless:
                    try:
                        trace = session.focus_trace()
                    except (OSError, RuntimeError):
                        print("focus trace unavailable", flush=True)
                    else:
                        print("last compositor focus targets:", trace[-16:], flush=True)
        except Exception:
            # Never print raw paths, environment, child output or IPC payloads.
            log = work / "login.log"
            if log.is_file():
                with log.open("rb") as stream:
                    data = stream.read(1 << 20)
                markers = ("compositor:", "daemon:", "ERROR", "Traceback", "셸만 다시 시작",
                           "복구 화면", "파일을 읽을 수 없습니다")
                print("guard log markers:", [m for m in markers if m.encode() in data], flush=True)
            raise
