# SPDX-License-Identifier: MIT
"""Explicit one-shot read-only engine inventory. No polling or auto-start."""
from concurrent.futures import ThreadPoolExecutor
import os
import selectors
import shutil
import subprocess
import time
from threading import Event
import unicodedata

from .core import CompatError, PACKAGE, command, valid_flatpak_ref, valid_id

MAX_OUTPUT = 256 * 1024
MAX_SECONDS = 4.0
ANDROID_SECONDS = 2 * MAX_SECONDS
WAIT_SLICE = .25


def _query_clock():
    # Linux BOOTTIME includes suspend; wall-clock corrections do not affect it.
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def bounded_query(argv, timeout=MAX_SECONDS, limit=MAX_OUTPUT, *, env=None):
    """Bound the immediate query child's stdout and deadline; discard stderr.

    Never signal a shared engine or service. A child that cannot be reaped
    promptly (e.g. kernel I/O stall) remains an OS-level limitation.
    """
    if os.geteuid() == 0:
        return "root-refused", ""
    deadline = _query_clock() + timeout
    environment = dict(os.environ if env is None else env, LC_ALL="C", LANG="C", NO_COLOR="1")
    try:
        process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, env=environment, shell=False)
    except OSError:
        return "start-failed", ""
    buffer = bytearray()
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while True:
                remaining = deadline - _query_clock()
                if remaining <= 0:
                    return "timeout", ""
                # A normal selector timeout excludes suspend. Recheck the
                # absolute deadline at least every slice while the query runs.
                if not selector.select(min(remaining, WAIT_SLICE)):
                    continue
                if _query_clock() >= deadline:
                    return "timeout", ""
                chunk = os.read(process.stdout.fileno(), min(8192, limit + 1 - len(buffer)))
                if not chunk:
                    break
                buffer.extend(chunk)
                if len(buffer) > limit:
                    return "output-limit", ""
        while True:
            remaining = deadline - _query_clock()
            if remaining <= 0:
                return "timeout", ""
            try:
                code = process.wait(timeout=min(remaining, WAIT_SLICE))
            except subprocess.TimeoutExpired:
                continue
            if _query_clock() >= deadline:
                return "timeout", ""
            if code != 0:
                return "query-failed", ""
            break
        try:
            text = buffer.decode("utf-8", errors="strict")
            return ("ok", text) if _query_clock() < deadline else ("timeout", "")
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


def flatpak_inventory(lookup=shutil.which, runner=bounded_query, *, scopes=('user', 'system')):
    if scopes not in (('user',), ('system',), ('user', 'system')):
        raise ValueError('invalid Flatpak scopes')
    try:
        binary = command("flatpak", lookup)
    except CompatError:
        return {"status": "command-missing", "apps": [], "sources": {}}
    # Independent read-only installations. Keep the existing per-query
    # limits and merge results in scope order, regardless of completion order.
    def argv(scope):
        return (binary, "list", "--app", "--" + scope, "--columns=ref:full")
    def read(scope):
        try:
            return runner(argv(scope))
        except (OSError, ValueError, RuntimeError):
            return "query-failed", ""

    if len(scopes) == 1:
        results = {scopes[0]: read(scopes[0])}
    else:
        # One auxiliary worker is sufficient for two independent queries.
        # A failed submit can have queued a task before starting its thread.
        # Do not let that task query anything until submission is acknowledged.
        accepted = False
        gate = Event()

        def auxiliary():
            gate.wait()
            return read(scopes[1]) if accepted else ("query-failed", "")

        with ThreadPoolExecutor(max_workers=1) as pool:
            try:
                try:
                    pending = pool.submit(auxiliary)
                except (OSError, RuntimeError):
                    pending = None
                else:
                    accepted = True
            finally:
                gate.set()
            if pending is None:
                # Cancel any unstarted rejected task before serial fallback.
                pool.shutdown(wait=True, cancel_futures=True)
                results = {scope: read(scope) for scope in scopes}
            else:
                results = {scopes[0]: read(scopes[0]), scopes[1]: pending.result()}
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


def parse_android_apps(text):
    """Parse the reported Name/packageName/categories records, never execute labels."""
    if not isinstance(text, str) or len(text) > MAX_OUTPUT:
        return [], 1
    apps, conflicts = {}, set()
    invalid = 0
    record = None

    def finish(item):
        nonlocal invalid
        if item is None:
            return
        name = item.get("name")
        package = item.get("package")
        if (item.get("bad") or not name or not package or not item.get("categories")
                or len(name) > 240 or any(unicodedata.category(ch) in ("Cc", "Cf", "Cs") for ch in name)):
            invalid += 1
            return
        try:
            valid_id(PACKAGE, package)
        except CompatError:
            invalid += 1
            return
        if package in conflicts:
            invalid += 1
            return
        previous = apps.get(package)
        if previous is not None and previous["name"] != name:
            del apps[package]
            conflicts.add(package)
            invalid += 1
            return
        apps[package] = {"engine": "android", "target": package, "app_id": package, "name": name}

    for line in text.split("\n"):
        line = line.rstrip("\r")
        if line.startswith("Name:"):
            finish(record)
            record = {"name": line[5:].strip()}
        elif line.startswith("packageName:") and record is not None:
            if "package" in record or record.get("categories"):
                record["bad"] = True
            record["package"] = line[len("packageName:"):].strip()
        elif line == "categories:" and record is not None:
            if record.get("categories") or "package" not in record:
                record["bad"] = True
            record["categories"] = True
        elif not line.strip() or (record is not None and record.get("categories") and line.startswith("\t")):
            continue
        else:
            invalid += 1
            if record is not None:
                record["bad"] = True
    finish(record)
    return sorted(apps.values(), key=lambda item: (item["name"].casefold(), item["app_id"])), invalid


def android_inventory(lookup=shutil.which, runner=None):
    """Explicit app listing, gated on reported running session/container.

    Upstream app list can unfreeze/refreeze on its own if state changes. The
    status check is a best-effort gate, not a transaction with the container.
    """
    try:
        binary = command("waydroid", lookup)
    except CompatError:
        return {"status": "command-missing", "apps": []}
    deadline = _query_clock() + ANDROID_SECONDS

    def query(argv):
        remaining = deadline - _query_clock()
        if remaining <= 0:
            return "timeout", ""
        # The production runner gets the smaller of the remaining budget
        # and its usual per-command limit. Keep the injected runner contract.
        result = (bounded_query(argv, timeout=min(remaining, MAX_SECONDS))
                  if runner is None else runner(argv))
        return result if _query_clock() < deadline else ("timeout", "")

    before_status, before_raw = query((binary, "status"))
    before = parse_waydroid_status(before_raw) if before_status == "ok" else {"status": before_status}
    if before["status"] != "reported-running":
        return {"status": "session-not-confirmed-running", "session_status": before["status"],
                "apps": [], "verification": "not-queried"}
    status, raw = query((binary, "app", "list"))
    if status != "ok":
        return {"status": status, "apps": [], "verification": "query-failed"}
    after_status, after_raw = query((binary, "status"))
    after = parse_waydroid_status(after_raw) if after_status == "ok" else {"status": after_status}
    if after["status"] != "reported-running":
        return {"status": "session-changed-or-unknown", "session_status": after["status"],
                "apps": [], "verification": "discarded"}
    apps, invalid = parse_android_apps(raw)
    if _query_clock() >= deadline:
        return {"status": "session-changed-or-unknown", "session_status": "timeout",
                "apps": [], "verification": "discarded"}
    # Upstream can return 0 with no stdout even when the service failed.
    result = "reported-apps" if apps and not invalid else "partial" if apps else "empty-or-unavailable"
    return {"status": result, "apps": apps, "invalid_count": invalid,
            "verification": "reported-app-records-only"}
