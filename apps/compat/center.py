# SPDX-License-Identifier: MIT
"""Independent Mallow Compat app center and verified detached launch entry."""
import argparse
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
import uuid

from .catalog import Catalog, ENGINES
from .core import CompatError, execute, probe, validate_plan_identity
from .prefixes import PrefixManager

ROOT = Path(__file__).resolve().parents[2]
LEASE_SECONDS = 60
DIGEST = re.compile(r"[0-9a-f]{64}")
REGISTER_ENGINES = ("auto", *sorted(ENGINES))


def plan_digest(plan):
    return hashlib.sha256(json.dumps(asdict(plan), sort_keys=True, ensure_ascii=True,
                                     separators=(",", ":")).encode("ascii")).hexdigest()


def general_user():
    if os.getuid() == 0 or os.getuid() != os.geteuid():
        raise CompatError("일반 사용자 계정에서만 앱 센터를 실행할 수 있습니다.")


def prepare_plan(store, app_id):
    Catalog.filename(app_id)
    plan = store.plan(app_id)
    if plan.operation != "launch":
        raise CompatError("앱 실행만 지원합니다.")
    validate_plan_identity(plan)
    return plan


def launch_checked(app_id, digest, *, store=None, executor=execute):
    general_user()
    if not isinstance(digest, str) or not DIGEST.fullmatch(digest):
        raise CompatError("실행 계획 식별자가 올바르지 않습니다.")
    plan = prepare_plan(Catalog() if store is None else store, app_id)
    if plan_digest(plan) != digest:
        raise CompatError("확인 이후 앱 실행 계획이 변경되었습니다. 다시 확인해 주세요.")
    return executor(plan)


class Center:
    """Non-Qt controller; all operations invoked by one serialized UI worker."""
    def __init__(self, store=None, manager=None, discovery=probe, clock=time.monotonic):
        self.store = Catalog() if store is None else store
        self.manager = PrefixManager() if manager is None else manager
        self.discovery = discovery
        self.clock = clock
        self.pending = None

    def cancel(self):
        self.pending = None

    def overview(self):
        self.cancel()
        catalog = self.store.list()
        prefixes = self.manager.list()
        engines = self.discovery()
        return {"apps": catalog["apps"], "invalid_count": catalog["invalid_count"],
                "prefixes": prefixes["prefixes"], "prefix_invalid_count": prefixes["invalid_count"],
                "engines": [{"engine": key, "status": value["status"]}
                            for key, value in engines["engines"].items()]}

    def register(self, name, engine, target, prefix):
        self.cancel()
        if engine not in REGISTER_ENGINES:
            raise CompatError("지원하는 앱 엔진을 선택해 주세요.")
        general_user()
        return self.store.add(name, engine, target, prefix or None)

    def prepare(self, app_id):
        self.cancel()
        plan = prepare_plan(self.store, app_id)
        token = uuid.uuid4().hex
        self.pending = (token, app_id, plan_digest(plan), self.clock() + LEASE_SECONDS)
        return {"token": token, "app_id": app_id, "plan": plan.public()}

    def confirm(self, token):
        pending, self.pending = self.pending, None
        if (pending is None or token != pending[0] or self.clock() >= pending[3]):
            raise CompatError("실행 확인이 만료되었거나 취소되었습니다.")
        general_user()
        _, app_id, digest, _ = pending
        plan = prepare_plan(self.store, app_id)
        if self.clock() >= pending[3]:
            raise CompatError("실행 확인이 만료되었습니다.")
        if plan_digest(plan) != digest:
            raise CompatError("실행 계획이 변경되었습니다. 다시 확인해 주세요.")
        # Only the registered ID and digest cross the detached process boundary.
        # Child independently checks the plan again, using existing core.execute.
        return ["-B", "-m", "apps.compat.center", "--launch", app_id, digest]


def main(argv=None):
    parser = argparse.ArgumentParser(description="Mallow Compat independent app center")
    parser.add_argument("--launch", nargs=2, metavar=("APP_ID", "DIGEST"), help=argparse.SUPPRESS)
    parser.add_argument("--check-runtime", action="store_true", help="load QML offscreen and exit")
    args = parser.parse_args(argv)
    try:
        if args.launch is not None:
            from apps.native.native_package import installed_bundle_guard
            with installed_bundle_guard(ROOT):
                code = launch_checked(*args.launch)
            return code if code >= 0 else 128 - code
        general_user()
        from .center_host import run_gui
        return run_gui(args.check_runtime)
    except (CompatError, OSError, ImportError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
