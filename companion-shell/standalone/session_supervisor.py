#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Own only the compositor launched for this login.

The private, same-UID control socket accepts probe/status/logout. No arbitrary PIDs,
shell commands, system-wide kills, or termination of other login sessions.
"""
import argparse
from contextlib import ExitStack
import errno
import os
from pathlib import Path
import selectors
import signal
import socket
import stat
import struct
import subprocess
import tempfile
import time

COMPOSITORS = ("kwin_wayland", "wayfire", "labwc", "Hyprland", "niri", "marshmallow-compositor")
MAX_CLIENTS = 8
REQUEST_TIMEOUT = 0.25
MAX_REQUEST = 32
ACCEPT_RETRY_SECONDS = 0.1
RETRYABLE_ACCEPT_ERRORS = frozenset({
    errno.ECONNABORTED, errno.EINTR, errno.EPROTO,
    errno.EMFILE, errno.ENFILE, errno.ENOBUFS, errno.ENOMEM,
})


def request_clock():
    # Requests must not remain valid across suspend. The graceful compositor
    # shutdown timer deliberately retains its existing monotonic semantics.
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def runtime_directory(value):
    path = Path(value)
    if not path.is_absolute():
        raise ValueError("XDG_RUNTIME_DIR must be absolute")
    metadata = path.stat()
    if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
        raise ValueError("XDG_RUNTIME_DIR must be private and owned by this user")
    return path


def read_request(connection, data):
    """Consume one available chunk; distinguish incomplete and invalid frames."""
    try:
        chunk = connection.recv(MAX_REQUEST - len(data))
    except BlockingIOError:
        return False, None
    if not chunk:
        return True, None
    data.extend(chunk)
    if b"\n" in data:
        return True, bytes(data) if data.count(b"\n") == 1 and data.endswith(b"\n") else None
    return len(data) >= MAX_REQUEST, None


def supervise(command, runtime, *, stop_timeout=8):
    code, stopped = run_session(command, runtime, os.environ, stop_timeout=stop_timeout)
    return code if code >= 0 else (0 if stopped else 128 - code)


def run_session(command, runtime, environ, *, log_fd=None, stop_timeout=8):
    """Return the child's raw status and whether its termination was requested."""
    runtime = runtime_directory(runtime)
    # tempfile's private directory also prevents stale sockets and PID reuse.
    with tempfile.TemporaryDirectory(prefix="mm-session-", dir=runtime) as directory:
        endpoint = str(Path(directory) / "control")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server, ExitStack() as stack:
            server.bind(endpoint)
            os.chmod(endpoint, 0o600)
            server.listen(4)
            server.setblocking(False)
            child = None
            stopping_since = None
            stop_requested = False
            def request_stop(_sig, _frame):
                # Signal handlers only record intent, including during Popen.
                nonlocal stop_requested
                stop_requested = True
            def terminate():
                nonlocal stopping_since
                if stopping_since is None and child.poll() is None:
                    stopping_since = time.monotonic()
                    child.terminate()
            def status():
                if stopping_since is None:
                    return b"ready\n"
                return b"stalled\n" if time.monotonic()-stopping_since >= stop_timeout else b"stopping\n"
            # Wake on a control request or a signal, rather than polling the
            # compositor four times per second throughout the session.
            selector = stack.enter_context(selectors.DefaultSelector())
            wake_reader, wake_writer = socket.socketpair()
            stack.enter_context(wake_reader)
            stack.enter_context(wake_writer)
            wake_reader.setblocking(False)
            wake_writer.setblocking(False)
            selector.register(server, selectors.EVENT_READ)
            selector.register(wake_reader, selectors.EVENT_READ)
            clients = {}
            accept_retry_at = None
            recovering_accepts = False
            # A launcher may inherit a blocked SIGCHLD. Match the startup
            # guard fallback without changing the mask inherited by the child.
            poll_timeout = 0.2 if signal.SIGCHLD in signal.pthread_sigmask(signal.SIG_BLOCK, []) else None

            def close_client(connection):
                clients.pop(connection)
                selector.unregister(connection)
                connection.close()
            old_fd = signal.set_wakeup_fd(wake_writer.fileno(), warn_on_full_buffer=False)
            stack.callback(signal.set_wakeup_fd, old_fd)
            for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGCHLD):
                handler = (lambda _sig, _frame: None) if sig == signal.SIGCHLD else request_stop
                stack.callback(signal.signal, sig, signal.signal(sig, handler))
            try:
                if stop_requested:
                    return 0, True
                child = subprocess.Popen(command, env={**environ, "MARSHMALLOW_SESSION_CONTROL": endpoint},
                                         stdout=log_fd, stderr=log_fd)
                # pidfd readiness is independent of the inherited SIGCHLD mask.
                if poll_timeout is not None:
                    try:
                        pidfd = os.pidfd_open(child.pid)
                    except (AttributeError, OSError):
                        pass
                    else:
                        try:
                            selector.register(pidfd, selectors.EVENT_READ)
                        except OSError:
                            # Opening a pidfd does not guarantee that the
                            # event backend can watch it. Keep bounded polling
                            # instead of terminating the live compositor.
                            os.close(pidfd)
                        else:
                            stack.callback(os.close, pidfd)
                            poll_timeout = None
                while child.poll() is None:
                    if stop_requested:
                        terminate()
                    if child.poll() is not None:
                        break
                    # A failed accept is local to the control endpoint. Keep
                    # observing the child and signals while the listener is
                    # temporarily disabled, without spinning on its backlog.
                    if accept_retry_at is not None and time.monotonic() >= accept_retry_at:
                        try:
                            selector.register(server, selectors.EVENT_READ)
                        except OSError as error:
                            if error.errno not in RETRYABLE_ACCEPT_ERRORS:
                                raise
                            accept_retry_at = time.monotonic() + ACCEPT_RETRY_SECONDS
                        else:
                            accept_retry_at = None
                    # Normally only incomplete clients need a timer. If
                    # SIGCHLD is blocked, bound the wait to observe child exit.
                    timeout = max(0, min(deadline for deadline, _, _ in clients.values()) - request_clock()) if clients else None
                    if poll_timeout is not None:
                        timeout = poll_timeout if timeout is None else min(timeout, poll_timeout)
                    if accept_retry_at is not None:
                        retry = max(0, accept_retry_at - time.monotonic())
                        timeout = retry if timeout is None else min(timeout, retry)
                    # Once the listener is available, explicitly observe an
                    # empty accept queue. A queued peer may have sent logout
                    # long before its server-side request deadline began.
                    draining = recovering_accepts and accept_retry_at is None
                    if draining:
                        timeout = 0
                    ready = {key.fileobj for key, _ in selector.select(timeout)}
                    if wake_reader in ready:
                        # A full buffer already guarantees a wakeup. One bounded
                        # read is enough; any remaining bytes wake the next wait.
                        wake_reader.recv(4096)
                    if stop_requested:
                        terminate()
                    if child.poll() is not None:
                        break
                    # Handle already accepted peers before admitting another.
                    # Each receives one bounded read per selector iteration.
                    for connection, (deadline, data, allow_logout) in list(clients.items()):
                        if request_clock() >= deadline:
                            close_client(connection)
                            continue
                        if connection not in ready:
                            continue
                        if stop_requested:
                            terminate()
                        if child.poll() is not None:
                            break
                        done = True
                        try:
                            done, request = read_request(connection, data)
                            if request_clock() >= deadline:
                                done = True
                                continue
                            if not done:
                                continue
                            if request == b"status\n":
                                connection.sendall(status())
                            elif request == b"probe\n" and stopping_since is None:
                                connection.sendall(b"ready\n")
                            elif request == b"logout\n" and allow_logout and stopping_since is None:
                                # Losing the acknowledgement must not cancel
                                # an already validated, one-shot logout.
                                try:
                                    connection.sendall(b"accepted\n")
                                finally:
                                    terminate()
                            else:
                                connection.sendall(b"denied\n")
                        except (OSError, ValueError):
                            done = True
                        finally:
                            if done:
                                close_client(connection)
                    if child.poll() is not None or (server not in ready and not draining):
                        continue
                    try:
                        connection, _ = server.accept()
                    except BlockingIOError:
                        recovering_accepts = False
                        continue
                    except OSError as error:
                        if error.errno not in RETRYABLE_ACCEPT_ERRORS:
                            raise
                        selector.unregister(server)
                        recovering_accepts = True
                        accept_retry_at = time.monotonic() + ACCEPT_RETRY_SECONDS
                        continue
                    admitted = False
                    try:
                        connection.setblocking(False)
                        _, uid, _ = struct.unpack("3i", connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")))
                        if uid == os.getuid() and len(clients) < MAX_CLIENTS:
                            # Finish fallible request initialization before
                            # transferring the socket to the selector.
                            # Only peers admitted after the queue was observed
                            # empty may request a destructive session action.
                            request = (request_clock() + REQUEST_TIMEOUT, bytearray(), not recovering_accepts)
                            selector.register(connection, selectors.EVENT_READ)
                            clients[connection] = request
                            admitted = True
                    except (OSError, ValueError):
                        pass
                    finally:
                        if not admitted:
                            connection.close()
                return child.returncode, stop_requested or stopping_since is not None
            finally:
                for connection in list(clients):
                    close_client(connection)
                if child is not None and child.poll() is None:
                    terminate()
                    # Do not forcibly kill a compositor with SIGKILL.
                    try:
                        child.wait(timeout=stop_timeout)
                    except subprocess.TimeoutExpired:
                        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command
    if command and command[0] == "--":
        command = command[1:]
    if not command or command[0] not in COMPOSITORS or os.getuid() == 0:
        parser.error("Run a generated compositor profile as an ordinary user")
    if os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY") or os.environ.get("WAYLAND_SOCKET"):
        parser.error("Do not launch inside an existing graphical session")
    return supervise(command, os.environ.get("XDG_RUNTIME_DIR", ""))


if __name__ == "__main__":
    raise SystemExit(main())
