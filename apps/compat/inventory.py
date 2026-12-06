# SPDX-License-Identifier: MIT
"""Explicit one-shot read-only engine inventory. No polling or auto-start."""
from concurrent.futures import ThreadPoolExecutor
import os
import selectors
import shutil
import subprocess
import time

from .core import CompatError, command, valid_flatpak_ref

MAX_OUTPUT = 256 * 1024
MAX_SECONDS = 4.0


def bounded_query(argv, timeout=MAX_SECONDS, limit=MAX_OUTPUT):
    """Bound the immediate query child's stdout and deadline; discard stderr.

    Never signal a shared engine or service. A child that cannot be reaped
    promptly (e.g. kernel I/O stall) remains an OS-level limitation.
    """
    if os.geteuid() == 0:
        return "root-refused", ""
    environment = dict(os.environ, LC_ALL="C", LANG="C", NO_COLOR="1")
    try:
        process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, env=environment, shell=False)
    except OSError:
        return "start-failed", ""
    deadline = time.monotonic() + timeout
    buffer = bytearray()
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not selector.select(remaining):
                    return "timeout", ""
                chunk = os.read(process.stdout.fileno(), min(8192, limit + 1 - len(buffer)))
                if not chunk:
                    break
                buffer.extend(chunk)
                if len(buffer) > limit:
                    return "output-limit", ""
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return "timeout", ""
        if process.wait(timeout=remaining) != 0:
            return "query-failed", ""
        try:
            return "ok", buffer.decode("utf-8", errors="strict")
        except UnicodeError:
            return "invalid-output", ""
    except subprocess.TimeoutExpired:
        return "timeout", ""
    except OSError:
        return "query-failed", ""
    finally:
        process.stdout.close()
        if process.poll() is None:
            try:
                process.kill()
                process.wait(timeout=1)
            except (OSError, subprocess.TimeoutExpired):
                pass


def parse_flatpak_refs(text):
    if not isinstance(text, str) or len(text) > MAX_OUTPUT:
        return [], 1
    refs, invalid = set(), 0
    for index, line in enumerate(text.splitlines()):
        line = line.strip()
        if not line or (index == 0 and line == "Ref"):
            continue
        # Some versions display ID/ARCH/BRANCH for --app lists.
        ref = "app/" + line if line.count("/") == 2 else line
        try:
            refs.add(valid_flatpak_ref(ref))
        except CompatError:
            invalid += 1
    return sorted(refs), invalid


def flatpak_inventory(lookup=shutil.which, runner=bounded_query):
    try:
        binary = command("flatpak", lookup)
    except CompatError:
        return {"status": "command-missing", "apps": [], "sources": {}}
    # Independent read-only installations. Keep the existing per-query
    # limits and merge results in scope order, regardless of completion order.
    scopes = ("user", "system")
    with ThreadPoolExecutor(max_workers=len(scopes)) as pool:
        pending = {scope: pool.submit(runner, (binary, "list", "--app", "--" + scope, "--columns=ref:full"))
                   for scope in scopes}
        results = {scope: future.result() for scope, future in pending.items()}
    sources, apps = {}, []
    for scope in scopes:
        status, raw = results[scope]
        if status != "ok":
            sources[scope] = {"status": status}
            continue
        refs, invalid = parse_flatpak_refs(raw)
        sources[scope] = {"status": "partial" if invalid else "ok", "invalid_count": invalid}
        apps.extend({"engine": "flatpak-" + scope, "target": ref, "app_id": ref.split("/")[1]}
                    for ref in refs)
    complete = all(x["status"] == "ok" for x in sources.values())
    return {"status": "snapshot" if complete else "partial-or-unavailable",
            "apps": apps, "sources": sources, "verification": "reported-installed-only"}


def parse_waydroid_status(text):
    values = {"session": None, "container": None}
    seen = set()
    if not isinstance(text, str) or len(text) > MAX_OUTPUT:
        return {"status": "unknown", **values}
    for line in text.splitlines():
        key, sep, value = line.partition(":")
        key = key.strip().lower()
        if key not in values:
            continue
        if not sep or key in seen:
            return {"status": "unknown", "session": None, "container": None}
        seen.add(key)
        value = value.strip()
        if value in ("RUNNING", "STOPPED", "FROZEN"):
            values[key] = value
    if values["session"] == "RUNNING" and values["container"] == "RUNNING":
        status = "reported-running"
    elif values["session"] == "STOPPED" or values["container"] in ("STOPPED", "FROZEN"):
        status = "not-running-or-frozen"
    else:
        status = "unknown"
    return {"status": status, **values}


def waydroid_status(lookup=shutil.which, runner=bounded_query):
    try:
        binary = command("waydroid", lookup)
    except CompatError:
        return {"status": "command-missing", "session": None, "container": None}
    result, raw = runner((binary, "status"))
    if result != "ok":
        return {"status": result, "session": None, "container": None}
    return {**parse_waydroid_status(raw), "verification": "reported-state-only"}
