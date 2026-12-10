#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Helper for the marshmallow-compositor `msg` IPC.

Talks only through the documented `marshmallow-compositor msg ...` command line
and its JSON replies; it shares no code with the compositor itself.
"""
import json
import os
import shutil
import subprocess
import sys

MAX_OUTPUT_BYTES = 262_144
MAX_ERROR_CHARS = 300
BIN_NAME = "marshmallow-compositor"
QUERIES = ("status", "outputs", "windows", "workspaces", "reload")


def find_compositor_bin():
    """Return the compositor executable path, or None when it cannot be found."""
    # The session launcher and installed wrapper publish the selected binary
    # separately from MARSHMALLOW_COMPOSITOR, which names the backend.
    override = os.environ.get("MARSHMALLOW_COMPOSITOR_BIN")
    if override:
        selected = shutil.which(override)
        # An explicitly selected executable must not silently fall back to a
        # potentially incompatible installed compositor.
        if selected is None:
            return None
        return selected if os.path.isabs(selected) else os.path.join(os.getcwd(), selected)
    # Retain compatibility with the old explicit path override, but never
    # execute a bare backend label such as "marshmallow" from the current dir.
    override = os.environ.get("MARSHMALLOW_COMPOSITOR")
    if override and os.sep in override and os.path.isfile(override) and os.access(override, os.X_OK):
        return override if os.path.isabs(override) else os.path.join(os.getcwd(), override)
    found = shutil.which(BIN_NAME)
    if found:
        return found
    local = os.path.join(os.path.expanduser("~"), ".local", "bin", BIN_NAME)
    if os.path.isfile(local) and os.access(local, os.X_OK):
        return local
    return None


def _error(message):
    text = " ".join(str(message).split())
    if len(text) > MAX_ERROR_CHARS:
        text = text[:MAX_ERROR_CHARS - 1] + "…"
    return {"ok": False, "error": text}


def _decode(data):
    return data.decode("utf-8", "replace") if isinstance(data, bytes) else (data or "")


def query(command, *, socket=None, timeout=2.0):
    """Run `marshmallow-compositor msg [--socket NAME] <command...>`.

    Always returns a dict; failures are `{"ok": False, "error": ...}`.
    """
    if not isinstance(command, (list, tuple)) or not command or not all(
        isinstance(part, str) for part in command
    ):
        return _error("command must be a non-empty list of strings")
    binary = find_compositor_bin()
    if binary is None:
        return _error("marshmallow-compositor executable not found")
    argv = [binary, "msg"]
    if socket:
        argv += ["--socket", str(socket)]
    argv += list(command)
    try:
        result = subprocess.run(
            argv, capture_output=True, timeout=timeout, check=False, stdin=subprocess.DEVNULL
        )
    except subprocess.TimeoutExpired:
        return _error(f"timed out after {timeout:g}s")
    except OSError as err:
        return _error(f"could not run compositor: {err}")
    stdout = result.stdout[: MAX_OUTPUT_BYTES + 1]
    if result.returncode != 0:
        detail = _decode(result.stderr).strip() or f"exit status {result.returncode}"
        return _error(detail)
    if len(stdout) > MAX_OUTPUT_BYTES:
        return _error("reply too large")
    try:
        reply = json.loads(_decode(stdout))
    except ValueError:
        return _error("invalid JSON reply: " + _decode(stdout).strip())
    if not isinstance(reply, dict):
        return _error("unexpected JSON reply (not an object)")
    return reply


def status(**kw):
    return query(["status"], **kw)


def outputs(**kw):
    return query(["outputs"], **kw)


def windows(**kw):
    return query(["windows"], **kw)


def workspaces(**kw):
    return query(["workspaces"], **kw)


def reload(**kw):
    return query(["reload"], **kw)


def action(name, **kw):
    return query(["action", name], **kw)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    usage = (
        "usage: compositor_ipc.py [--socket NAME] "
        "status|outputs|windows|workspaces|reload|action NAME"
    )
    socket = None
    if len(argv) >= 2 and argv[0] == "--socket":
        socket, argv = argv[1], argv[2:]
    if len(argv) == 1 and argv[0] in QUERIES:
        command = [argv[0]]
    elif len(argv) == 2 and argv[0] == "action" and argv[1]:
        command = argv
    else:
        print(usage, file=sys.stderr)
        return 2
    reply = query(command, socket=socket)
    print(json.dumps(reply, ensure_ascii=False))
    return 0 if reply.get("ok") is True else 1


if __name__ == "__main__":
    sys.exit(main())
