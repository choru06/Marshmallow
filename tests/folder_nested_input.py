# SPDX-License-Identifier: MIT
"""Allowlisted XTEST input on a fresh Xvfb display. Never use a caller's X server."""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import secrets
import select
import subprocess
import tempfile


def _isolated_env():
    env = os.environ.copy()
    for key in ("DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY", "WAYLAND_SOCKET"):
        env.pop(key, None)
    return env


def _authority(path, number, cookie):
    path.touch(mode=0o600)
    # Keep the cookie out of argv and any diagnostic output.
    subprocess.run(["xauth", "-q", "-f", str(path)], env=_isolated_env(),
                   input=f"add :{number} . {cookie}\n", text=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   timeout=5, check=True)


class _Display:
    def __init__(self, server, number, auth):
        self._server = server
        self._number = number
        self._auth = auth
        self._used = False

    @property
    def environment(self):
        return {"DISPLAY": f":{self._number}", "XAUTHORITY": str(self._auth)}

    def _run(self, *args):
        if self._server.poll() is not None:
            raise RuntimeError("private Xvfb exited")
        result = subprocess.run(["xdotool", *args], env={**_isolated_env(), **self.environment},
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                text=True, timeout=5, check=True)
        return result.stdout.strip()

    def send_super_e(self, compositor):
        """Require the sole visible nested compositor, and never replay a lost reply."""
        if self._used or self._server.poll() is not None or compositor.poll() is not None:
            raise RuntimeError("expected a fresh live nested display and compositor")
        self._send(compositor, "Super_L+e")

    def session_key(self, compositor, step):
        # Fixed steps, not a general input interface. Each requires fresh
        # ownership and focus checks; never refocus after a lost key.
        keys = {"prompt": "Super_L+Shift_L+e", "escape": "Escape", "next": "Tab",
                "activate": "Return", "workspace": "Super_L+2",
                "emergency": "Super_L+Control_L+Alt_L+Escape"}
        if self._server.poll() is not None or compositor.poll() is not None:
            raise RuntimeError("nested session is not running")
        self._send(compositor, keys[step])

    def _send(self, compositor, chord):
        window = self._run("search", "--onlyvisible", "--name", r"^Marshmallow compositor \(nested\)$")
        if not re.fullmatch(r"[1-9][0-9]*", window) or self._run("getwindowpid", window) != str(compositor.pid):
            raise RuntimeError("expected exactly one visible window owned by the nested compositor")
        if not self._used:
            self._used = True
            self._run("windowfocus", "--sync", window)
        if self._run("getwindowfocus") != window or compositor.poll() is not None:
            raise RuntimeError("nested compositor did not keep focus")
        # No --window: XTEST targets the focused window of this private display.
        self._run("key", chord)


@contextmanager
def start_display():
    """Start a dedicated X server with no network listener and fresh authorization."""
    with tempfile.TemporaryDirectory(prefix="mallow-nested-") as tmp:
        cookie = secrets.token_hex(16)
        server_auth = Path(tmp) / "server"
        # Xvfb loads the cookies in this file before reporting its chosen display.
        _authority(server_auth, 0, cookie)
        with subprocess.Popen(["Xvfb", "-displayfd", "1", "-nolisten", "tcp", "-noreset",
                               "-auth", str(server_auth), "-screen", "0", "1280x800x24"],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              env=_isolated_env()) as server:
            try:
                if not select.select([server.stdout], [], [], 10)[0]:
                    raise RuntimeError("private Xvfb did not start")
                line = os.read(server.stdout.fileno(), 64)
                if not re.fullmatch(rb"[0-9]{1,5}\n", line) or server.poll() is not None:
                    raise RuntimeError("private Xvfb did not allocate a display")
                number = int(line)
                auth = Path(tmp) / "client"
                _authority(auth, number, cookie)
                yield _Display(server, number, auth)
            finally:
                if server.poll() is None:
                    server.terminate()
                    try:
                        server.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        server.kill()
