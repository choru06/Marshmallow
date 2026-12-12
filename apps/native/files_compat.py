# SPDX-License-Identifier: MIT
"""Compatibility discovery, approval and invocation for a selected file."""
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
from dataclasses import asdict

from apps.compat.core import (CompatError, FILE_RUNTIME_ARGS, SUFFIXES, execute,
                              make_plan, routes, strict_object, validate_plan_identity)
from .files_preview import document_suffix, file_identity
from .files_open import UNSAFE_PATH

COMPAT_SUFFIXES = frozenset(SUFFIXES) | {".elf", ".bin"} | frozenset(
    suffix for suffixes, _ in FILE_RUNTIME_ARGS.values() for suffix in suffixes
)


def compat_candidate(path, mode):
    if (not isinstance(path, str) or not os.path.isabs(path)
            or not stat.S_ISREG(mode) or len(path) > 4096
            or UNSAFE_PATH.search(path) is not None):
        return False
    return _compat_suffix_allowed(document_suffix(path), mode)


def _compat_suffix_allowed(suffix, mode):
    # Metadata only during scanning. Extensionless/executable files may be ELF.
    return suffix in COMPAT_SUFFIXES or not suffix or bool(mode & 0o111)


def inspect_compat(path, expected, lookup=shutil.which):
    """Recheck the scanned file before and after bounded header inspection.

    A read-only hint, not race-free trust validation or execution approval.
    """
    before = os.lstat(path)
    if not compat_candidate(path, before.st_mode) or file_identity(before) != expected:
        raise ValueError("file changed or unsupported")
    if str(Path(path).resolve(strict=True)) != path:
        raise ValueError("file path changed")
    # Installation guidance is not needed to classify directory entries.
    # Import only on an explicit, validated inspection, before the final
    # identity check so a change during first import is still detected.
    from apps.compat.setup import route_preparation, setup_report
    result = routes(path, lookup=lookup)
    after = os.lstat(path)
    if (not compat_candidate(path, after.st_mode) or file_identity(after) != expected
            or str(Path(path).resolve(strict=True)) != path):
        raise ValueError("file changed during inspection")
    # Enrich only after the file identity checks. PATH/package hints are
    # advisory, and do not become part of the executable approval payload.
    return route_preparation(result, setup_report(lookup=lookup))


def apk_readiness(path, expected, lookup=shutil.which):
    """An explicit APK-only query, separate from planning and approval."""
    from apps.compat.package_readiness import readiness
    def unchanged():
        info = os.lstat(path)
        return (compat_candidate(path, info.st_mode) and file_identity(info) == expected
                and str(Path(path).resolve(strict=True)) == path)
    if Path(path).suffix.lower() != ".apk" or not unchanged():
        raise CompatError("선택한 APK 파일을 다시 확인해 주세요.")
    report = readiness("apk", path, lookup=lookup)
    if not unchanged():
        raise CompatError("진단 중 선택한 APK 파일이 바뀌었습니다.")
    return report


def elf_library_readiness(path, expected, sysroot=None):
    """Explicit bounded metadata query, independent of executable approval."""
    from apps.compat.elf_libraries import library_report
    def unchanged():
        info = os.lstat(path)
        return (compat_candidate(path, info.st_mode) and file_identity(info) == expected
                and str(Path(path).resolve(strict=True)) == path)
    if not unchanged():
        raise CompatError("선택한 ELF 파일을 다시 확인해 주세요.")
    report = library_report(path, sysroot=sysroot)
    if not unchanged():
        raise CompatError("진단 중 선택한 ELF 파일이 바뀌었습니다.")
    return report


MAX_APPROVAL_BYTES = 65536


def prepare_compat(path, expected, engine, prefix=None, lookup=shutil.which, *, sysroot=None):
    """Build a plan for an explicit candidate without executing it."""
    info = inspect_compat(path, expected, lookup)
    candidate = next((item for item in info["candidates"]
                      if item["engine"] == engine), None)
    if candidate is None or (candidate["status"] not in ("command-found", "file-required")
                             and not (engine == "wine" and prefix)):
        raise CompatError("선택한 호환 엔진을 사용할 수 없습니다.")
    plan = make_plan(engine, path, prefix, lookup=lookup,
                     **({"sysroot": sysroot} if sysroot is not None else {}))
    if plan.operation != candidate["operation"]:
        raise CompatError("실행 작업이 변경되었습니다.")
    validate_plan_identity(plan)
    # Require the planned target to match the original scanned inode, not
    # merely whichever file the planner happened to resolve at that instant.
    if not any(p == path and not directory and fp is not None
               and fp[0] == path and (fp[1], fp[2], fp[5], fp[6], fp[7]) == expected
               for p, directory, fp in plan.identities):
        raise CompatError("선택한 파일이 변경되었습니다.")
    current = os.lstat(path)
    if not compat_candidate(path, current.st_mode) or file_identity(current) != expected:
        raise CompatError("선택한 파일이 변경되었습니다.")
    return plan


def approval_payload(path, expected, plan):
    """Serialize the approved snapshot, not a shell command."""
    data = json.dumps({"path": path, "expected": list(expected),
                       "plan": asdict(plan)}, ensure_ascii=True, sort_keys=True,
                      allow_nan=False, separators=(",", ":"))
    if len(data.encode("utf-8")) > MAX_APPROVAL_BYTES:
        raise CompatError("실행 계획이 너무 큽니다.")
    return data


def run_approved(payload, lookup=shutil.which):
    """Rebuild from an allowlisted file route and compare every approved field."""
    if not isinstance(payload, str) or len(payload.encode("utf-8")) > MAX_APPROVAL_BYTES:
        raise CompatError("실행 계획이 올바르지 않습니다.")
    try:
        request = json.loads(payload, object_pairs_hook=strict_object)
        # Preserve scalar types in comparisons and reject non-finite numbers before replanning.
        canonical = json.dumps(request, ensure_ascii=True, sort_keys=True,
                               allow_nan=False, separators=(",", ":"))
        if not isinstance(request, dict) or set(request) != {"path", "expected", "plan"}:
            raise ValueError("invalid request")
        expected = request["expected"]
        approved = request["plan"]
        if (not isinstance(request["path"], str) or not isinstance(expected, list)
                or len(expected) != 5 or any(type(value) is not int for value in expected)
                or not isinstance(approved, dict)
                or set(approved) != {"engine", "operation", "argv", "environment", "identities", "wine_engine_dir",
                                     "arguments", "cwd", "python_venv"}
                or not isinstance(approved["engine"], str)):
            raise ValueError("invalid snapshot")
        environment = dict(approved["environment"])
        plan = prepare_compat(request["path"], tuple(expected), approved["engine"],
                              environment.get("WINEPREFIX"), lookup,
                              **({"sysroot": environment["QEMU_LD_PREFIX"]} if "QEMU_LD_PREFIX" in environment else {}))
        if approval_payload(request["path"], expected, plan) != canonical:
            raise CompatError("승인한 실행 계획이 변경되었습니다. 다시 확인해 주세요.")
    except (OSError, TypeError, KeyError, ValueError, RecursionError) as exc:
        if isinstance(exc, CompatError):
            raise
        raise CompatError("실행 계획을 다시 확인해 주세요.") from exc
    return execute(plan)


def start_approved(path, expected, plan):
    """Spawn one detached supervisor; it keeps the normal Wine lifecycle guard.

    The supervisor is reaped by the browser while open. Closing the browser
    never stops an explicitly approved app or its supervisor.
    """
    if os.geteuid() == 0:
        raise CompatError("관리자(root) 계정에서는 앱을 실행하지 않습니다.")
    validate_plan_identity(plan)
    current = os.lstat(path)
    if not compat_candidate(path, current.st_mode) or file_identity(current) != expected:
        raise CompatError("선택한 파일이 변경되었습니다.")
    payload = approval_payload(path, expected, plan)
    root = Path(__file__).resolve().parents[2]
    return subprocess.Popen(
        [sys.executable, "-E", "-s", "-B", "-m", "apps.native.files_compat", payload],
        cwd=str(root), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, shell=False, start_new_session=True,
    )


def main():
    from .bundle_guard import installed_bundle_guard

    if len(sys.argv) != 2 or os.geteuid() == 0:
        return 2
    try:
        with installed_bundle_guard(Path(__file__).resolve().parents[2]):
            code = run_approved(sys.argv[1])
    except (OSError, ValueError, RuntimeError):
        return 2
    return code if code >= 0 else 128 - code


if __name__ == "__main__":
    raise SystemExit(main())
