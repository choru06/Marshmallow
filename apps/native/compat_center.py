# SPDX-License-Identifier: MIT
"""Catalog-based launch approval shared by the native app center and supervisor."""
from dataclasses import asdict
import json
import os
from pathlib import Path
import subprocess
import sys

from apps.compat.catalog import Catalog, ENGINES, strict_object
from apps.compat.experience import recorded_execute
from apps.compat.launch_profile import SUPPORTED
from apps.compat.core import CompatError, FILE_ENGINES, SCOPED_ENGINES, QEMU_ELF, execute, validate_plan_identity

MAX_PAYLOAD = 65536


def engine_options():
    return [{"id": engine, "target": "file" if engine in FILE_ENGINES else
             "scope" if engine in SCOPED_ENGINES else "id",
             "prefix": engine == "wine", "supports_sysroot": engine in QEMU_ELF,
             "supports_profile": engine in SUPPORTED}
            for engine in sorted(ENGINES)]


def add_app(store, name, engine, target, prefix, sysroot=None, profile=None):
    if engine not in ENGINES:
        raise CompatError("등록 가능한 실행 엔진을 선택해 주세요.")
    if engine in FILE_ENGINES and not os.path.isabs(target):
        raise CompatError("파일의 절대 경로를 입력해 주세요.")
    if prefix and not os.path.isabs(prefix):
        raise CompatError("Wine 환경의 절대 경로를 입력해 주세요.")
    if engine == "wine" and not prefix:
        raise CompatError("기존 Wine 환경 경로를 지정해 주세요.")
    options = {"sysroot": sysroot} if sysroot else {}
    if profile is not None:
        options["profile"] = profile
    return store.add(name, engine, target, prefix or None, **options)


def prepare_app(store, app_id):
    plan = store.plan(app_id)
    if plan.operation != "launch":
        raise CompatError("등록한 앱의 실행 작업이 변경되었습니다.")
    validate_plan_identity(plan)
    return plan


def catalog_payload(app_id, plan):
    data = json.dumps({"id": app_id, "plan": asdict(plan)}, ensure_ascii=True,
                      sort_keys=True, allow_nan=False, separators=(",", ":"))
    if len(data.encode("utf-8")) > MAX_PAYLOAD:
        raise CompatError("실행 계획이 너무 큽니다.")
    return data


def run_catalog_approved(payload, store=None):
    """Never execute caller-supplied argv; rebuild the exact catalog plan."""
    if not isinstance(payload, str) or len(payload.encode("utf-8")) > MAX_PAYLOAD:
        raise CompatError("실행 계획이 올바르지 않습니다.")
    try:
        request = json.loads(payload, object_pairs_hook=strict_object)
        # Preserve scalar types in comparisons and reject non-finite numbers before replanning.
        canonical = json.dumps(request, ensure_ascii=True, sort_keys=True,
                               allow_nan=False, separators=(",", ":"))
        if (not isinstance(request, dict) or set(request) != {"id", "plan"}
                or not isinstance(request["id"], str) or not isinstance(request["plan"], dict)):
            raise ValueError("invalid approval")
        store = Catalog() if store is None else store
        plan = prepare_app(store, request["id"])
        if catalog_payload(request["id"], plan) != canonical:
            raise CompatError("승인한 앱 실행 계획이 변경되었습니다. 다시 확인해 주세요.")
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        if isinstance(exc, CompatError):
            raise
        raise CompatError("앱 실행 계획을 다시 확인해 주세요.") from exc
    return recorded_execute(store, request["id"], plan, execute)


def start_catalog_approved(app_id, plan):
    if os.geteuid() == 0:
        raise CompatError("관리자(root) 계정에서는 앱을 실행하지 않습니다.")
    validate_plan_identity(plan)
    root = Path(__file__).resolve().parents[2]
    return subprocess.Popen(
        [sys.executable, "-E", "-s", "-B", "-m", "apps.native.compat_center",
         catalog_payload(app_id, plan)],
        cwd=str(root), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, shell=False, start_new_session=True,
    )


def main():
    from .native_package import installed_bundle_guard
    if len(sys.argv) != 2 or os.geteuid() == 0:
        return 2
    try:
        with installed_bundle_guard(Path(__file__).resolve().parents[2]):
            code = run_catalog_approved(sys.argv[1])
    except (OSError, ValueError, RuntimeError):
        return 2
    return code if code >= 0 else 128 - code


if __name__ == "__main__":
    raise SystemExit(main())
