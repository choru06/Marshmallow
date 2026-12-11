#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Helper for the marshmallow-compositor `msg` IPC.

Talks only through the documented `marshmallow-compositor msg ...` command line
and its JSON replies; it shares no code with the compositor itself.
"""
import json
import math
import os
import selectors
import shutil
import subprocess
import sys
import time

MAX_OUTPUT_BYTES = 262_144
MAX_ERROR_CHARS = 300
MAX_JSON_DEPTH = 64
WAIT_SLICE = 0.25
REAP_TIMEOUT = 0.25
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


class _OutputLimit(ValueError):
    pass


def _bounded_run(argv, *, timeout):
    """Read both pipes under independent byte caps and one execution deadline."""
    deadline = time.clock_gettime(time.CLOCK_BOOTTIME) + timeout

    def remaining():
        left = deadline - time.clock_gettime(time.CLOCK_BOOTTIME)
        if left <= 0:
            raise subprocess.TimeoutExpired(argv, timeout)
        return left

    # Popen's context manager performs an unbounded wait on exit.
    child = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, bufsize=0)
    try:
        stdout, stderr = bytearray(), bytearray()
        with selectors.DefaultSelector() as ready:
            ready.register(child.stdout, selectors.EVENT_READ, (stdout, "reply too large"))
            ready.register(child.stderr, selectors.EVENT_READ, (stderr, "error output too large"))
            while ready.get_map():
                # Relative selector waits may not count suspended time.
                events = ready.select(min(remaining(), WAIT_SLICE))
                remaining()
                for key, _ in events:
                    buffer, error = key.data
                    # Read at most one byte beyond the limit: an exact-cap
                    # reply may be followed by EOF and is still legal.
                    chunk = os.read(key.fd, min(65536, MAX_OUTPUT_BYTES + 1 - len(buffer)))
                    remaining()
                    if not chunk:
                        ready.unregister(key.fileobj)
                        continue
                    if len(buffer) + len(chunk) > MAX_OUTPUT_BYTES:
                        raise _OutputLimit(error)
                    buffer.extend(chunk)
        # EOF does not imply exit. The same deadline owns the final wait.
        while True:
            try:
                code = child.wait(timeout=min(remaining(), WAIT_SLICE))
            except subprocess.TimeoutExpired:
                remaining()
                continue
            remaining()
            break
        return subprocess.CompletedProcess(argv, code, bytes(stdout), bytes(stderr))
    finally:
        # Only terminate the child we started; never signal a process group.
        # Do not let a kernel-blocked child hide the original failure.
        try:
            child.stdout.close()
        finally:
            try:
                child.stderr.close()
            finally:
                if child.poll() is None:
                    try:
                        child.kill()
                        child.wait(timeout=REAP_TIMEOUT)
                    except (OSError, subprocess.TimeoutExpired):
                        pass


def _check_json_depth(data):
    if data.count(b"[") + data.count(b"{") <= MAX_JSON_DEPTH:
        return
    depth = 0
    quoted = escaped = False
    for byte in data:
        if quoted:
            if escaped:
                escaped = False
            elif byte == 92:
                escaped = True
            elif byte == 34:
                quoted = False
        elif byte == 34:
            quoted = True
        elif byte in (91, 123):
            depth += 1
            if depth > MAX_JSON_DEPTH:
                raise ValueError("JSON reply nesting too deep")
        elif byte in (93, 125):
            depth -= 1


def _reject_constant(value):
    raise ValueError("non-JSON numeric constant: " + value)


def _finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("JSON number is not finite")
    return number


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def _check_json_strings(value):
    # Escaped lone surrogates cannot be emitted as UTF-8. Depth is bounded.
    if isinstance(value, str):
        value.encode("utf-8")
    elif isinstance(value, dict):
        for key, item in value.items():
            key.encode("utf-8")
            _check_json_strings(item)
    elif isinstance(value, list):
        for item in value:
            _check_json_strings(item)


def query(command, *, socket=None, timeout=2.0):
    """Run `marshmallow-compositor msg [--socket NAME] <command...>`.

    Always returns a dict; failures are `{"ok": False, "error": ...}`.
    """
    if not isinstance(command, (list, tuple)) or not command or not all(
        isinstance(part, str) for part in command
    ):
        return _error("command must be a non-empty list of strings")
    if type(timeout) not in (int, float) or not 0 <= timeout < float("inf"):
        return _error("invalid timeout")
    try:
        timeout = float(timeout)
    except OverflowError:
        return _error("invalid timeout")
    if timeout == float("inf"):
        return _error("invalid timeout")
    binary = find_compositor_bin()
    if binary is None:
        return _error("marshmallow-compositor executable not found")
    argv = [binary, "msg"]
    if socket:
        argv += ["--socket", str(socket)]
    argv += list(command)
    try:
        result = _bounded_run(argv, timeout=timeout)
    except _OutputLimit as err:
        return _error(err)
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
        _check_json_depth(stdout)
        reply = json.loads(stdout.decode("utf-8"), parse_constant=_reject_constant,
                           parse_float=_finite_float, object_pairs_hook=_unique_object)
        if b"\\u" in stdout:
            _check_json_strings(reply)
    except (ValueError, RecursionError):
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
