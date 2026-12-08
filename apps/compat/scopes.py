# SPDX-License-Identifier: MIT
"""Opt-in systemd user scope invocation and two-point accounting observations."""
import argparse
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import uuid

from .catalog import Catalog
from .core import CompatError, command, execute, validate_plan_identity
from .identity import optional_fingerprint
from .inventory import bounded_query
from .prefixes import PrefixManager

UNIT = re.compile(r"mallow-compat-[0-9a-f]{32}\.scope")
HEX = re.compile(r"[0-9a-f]{64}")
INVOCATION = re.compile(r"[0-9a-f]{32}")
PROPERTIES = ("Id", "LoadState", "ActiveState", "SubState", "Transient", "ControlGroup",
              "InvocationID", "MemoryCurrent", "MemoryPeak", "CPUUsageNSec", "TasksCurrent")
COUNTERS = {"MemoryCurrent": "memory_current_bytes", "MemoryPeak": "memory_peak_bytes",
            "CPUUsageNSec": "cpu_usage_nsec", "TasksCurrent": "tasks_current"}
MAX_OUTPUT = 16384
UNAVAILABLE = (1 << 64) - 1


def require_user():
    if os.getuid() == 0 or os.getuid() != os.geteuid():
        raise CompatError("일반 사용자 세션에서만 scope 실행을 지원합니다.")


def unit_name(value):
    if not isinstance(value, str) or not UNIT.fullmatch(value):
        raise CompatError("마시멜로 scope 식별자를 확인해 주세요.")
    return value


def plan_digest(plan):
    # Internal cross-process equality check, not a signature or authorization.
    raw = json.dumps(asdict(plan), sort_keys=True, ensure_ascii=True,
                     separators=(",", ":")).encode("ascii")
    return hashlib.sha256(raw).hexdigest()


def eligible_plan(app_id, store=None, manager=None):
    store = Catalog() if store is None else store
    plan = store.plan(app_id)
    if plan.operation != "launch" or plan.engine not in ("wine", "appimage"):
        raise CompatError("관리 Wine 앱과 AppImage만 scope 실행을 지원합니다.")
    if plan.engine == "wine":
        manager = PrefixManager() if manager is None else manager
        value = dict(plan.environment).get("WINEPREFIX")
        try:
            path = Path(value)
            root = manager.root.resolve(strict=True)
        except (TypeError, OSError, RuntimeError) as exc:
            raise CompatError("관리 Wine 환경을 확인해 주세요.") from exc
        if path.parent != root:
            raise CompatError("외부 Wine 환경은 scope 실행 대상으로 지원하지 않습니다.")
        detail = manager.detail(path.name)
        if detail["path"] != value or detail["state"] != "layout-present":
            raise CompatError("초기화 구조가 확인된 관리 Wine 환경을 선택해 주세요.")
    validate_plan_identity(plan)
    return plan


def read_membership(path=Path("/proc/self/cgroup")):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                return None
            raw = stream.read(MAX_OUTPUT + 1)
        if len(raw) > MAX_OUTPUT:
            return None
        text = raw.decode("ascii")
    except (OSError, UnicodeError):
        return None
    values = [line[3:] for line in text.splitlines() if line.startswith("0::")]
    if len(values) != 1:
        return None
    value = values[0]
    if not value.startswith("/") or len(value) > 4096:
        return None
    parts = value[1:].split("/")
    if (len(parts) > 64 or any(not p or p in (".", "..") or len(p) > 255
            or "\\" in p or any(ord(c) < 32 or ord(c) == 127 for c in p) for p in parts)):
        return None
    return value


def counter(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,20}", value):
        return None
    number = int(value)
    return number if number < UNAVAILABLE else None


def parse_scope(text, unit, membership):
    """Require exact self-membership and a transient running scope generation."""
    unit_name(unit)
    if (not isinstance(text, str) or len(text) > MAX_OUTPUT
            or not isinstance(membership, str) or not membership.endswith("/" + unit)):
        return None
    data = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if not sep or key not in PROPERTIES or key in data:
            return None
        data[key] = value
    expected = {"Id": unit, "LoadState": "loaded", "ActiveState": "active",
                "SubState": "running", "Transient": "yes", "ControlGroup": membership}
    if any(data.get(key) != value for key, value in expected.items()):
        return None
    generation = data.get("InvocationID", "")
    if not INVOCATION.fullmatch(generation) or generation == "0" * 32:
        return None
    return {"generation": generation,
            "counters": {public: counter(data.get(prop)) for prop, public in COUNTERS.items()}}


def observe_scope(unit, *, lookup=shutil.which, runner=bounded_query, membership=read_membership):
    unit_name(unit)
    before = membership()
    if before is None or not before.endswith("/" + unit):
        return None
    binary = command("systemctl", lookup)
    argv = (binary, "--user", "--no-pager", "--no-ask-password", "show", "--all",
            "--property=" + ",".join(PROPERTIES), "--", unit)
    status, text = runner(argv, timeout=4, limit=MAX_OUTPUT)
    if status != "ok" or membership() != before:
        return None
    return parse_scope(text, unit, before)


def scope_result(before, after, code):
    same = before is not None and after is not None and before["generation"] == after["generation"]
    first = before["counters"] if before is not None else None
    last = after["counters"] if same else None
    delta = None
    if same:
        a, b = first["cpu_usage_nsec"], last["cpu_usage_nsec"]
        if a is not None and b is not None and b >= a:
            delta = b - a
    return {"status": "invocation-returned",
            "returncode": code,
            "accounting": "same-scope-observations" if same else "unavailable-or-changed",
            "before": first if same else None, "after": last,
            "cpu_delta_nsec": delta,
            "verification": "direct-invocation-and-visible-scope-only",
            "app_scope_verified": False, "all_processes_exited": None,
            "safe_to_stop": False, "safe_to_backup": False}


def in_scope(app_id, unit, digest, *, store=None, manager=None,
             observer=observe_scope, executor=execute):
    require_user()
    unit_name(unit)
    if not isinstance(digest, str) or not HEX.fullmatch(digest):
        raise CompatError("실행 계획 식별자를 확인해 주세요.")
    plan = eligible_plan(app_id, store, manager)
    if plan_digest(plan) != digest:
        raise CompatError("scope 생성 중 앱 등록 또는 실행 환경이 변경되었습니다.")
    before = observer(unit)
    if before is None:
        raise CompatError("현재 사용자 scope 소속을 확인하지 못했습니다. 앱을 실행하지 않습니다.")
    # Core retains its existing managed prefix lock, env and identity checks.
    code = executor(plan)
    try:
        after = observer(unit)
    except (CompatError, OSError):
        after = None
    return scope_result(before, after, code)


def invocation_argv(app_id, plan, unit, *, lookup=shutil.which, python=None):
    Catalog.filename(app_id)
    unit_name(unit)
    runner = command("systemd-run", lookup)
    interpreter = sys.executable if python is None else python
    for path in (runner, interpreter):
        if (not isinstance(path, str) or not os.path.isabs(path)
                or optional_fingerprint(path) is None or not os.access(path, os.X_OK)):
            raise CompatError("systemd-run 및 Python 실행 파일을 확인해 주세요.")
    # No user-controlled target, properties or arbitrary argv are interpolated.
    # --expand-environment=no requires systemd >=254; no silent fallback.
    return (runner, "--user", "--scope", "--quiet", "--no-ask-password",
            "--expand-environment=no", "--unit=" + unit,
            "--property=MemoryAccounting=yes", "--property=CPUAccounting=yes",
            "--property=TasksAccounting=yes", "--", interpreter, "-B", "-m",
            "apps.compat.scopes", "_child", app_id, unit, plan_digest(plan))


def preview(app_id, store=None, manager=None):
    plan = eligible_plan(app_id, store, manager)
    return {"operation": "scope-preview", "plan": plan.public(),
            "scope_kind": "systemd-user-transient", "accounting_requested": True,
            "execution_supported_if_manager_available": True,
            "verification": "not-started", "app_scope_verified": False,
            "safe_to_stop": False}


def launch(app_id, *, store=None, manager=None, lookup=shutil.which, run=subprocess.run):
    require_user()
    plan = eligible_plan(app_id, store, manager)
    unit = "mallow-compat-" + uuid.uuid4().hex + ".scope"
    argv = invocation_argv(app_id, plan, unit, lookup=lookup)
    validate_plan_identity(plan)
    try:
        # Foreground. No timeout, signal forwarding, auto-stop, or retries.
        # The app may legitimately run for hours. systemd-run is synchronous.
        result = run(argv, shell=False, check=False)
    except OSError as exc:
        raise CompatError("사용자 scope 실행을 시작하지 못했습니다.") from exc
    return result.returncode


def exit_status(code):
    return code if code >= 0 else 128 - code


def main(argv=None):
    parser = argparse.ArgumentParser(description="Mallow Compat opt-in user scope execution")
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("plan", "run"):
        sub.add_parser(action).add_argument("app_id")
    child = sub.add_parser("_child", help=argparse.SUPPRESS)
    child.add_argument("app_id")
    child.add_argument("unit")
    child.add_argument("digest")
    args = parser.parse_args(argv)
    try:
        if args.action == "plan":
            print(json.dumps(preview(args.app_id), ensure_ascii=False, indent=2))
            return 0
        if args.action == "run":
            return exit_status(launch(args.app_id))
        result = in_scope(args.app_id, args.unit, args.digest)
        # Preserve the application's stdout; accounting is one stderr record.
        print(json.dumps(result, ensure_ascii=False), file=sys.stderr, flush=True)
        return exit_status(result["returncode"])
    except CompatError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
