# SPDX-License-Identifier: MIT
"""Qt-independent child entrypoint for an explicitly confirmed GUI launch."""
import argparse
import os
from pathlib import Path
import re
import sys

from .catalog import Catalog
from .core import CompatError, execute, validate_plan_identity
from .gui_model import APPROVAL_SECONDS, approval_clock, plan_digest

ROOT = Path(__file__).resolve().parents[2]
DIGEST = re.compile(r"[0-9a-f]{64}")
DEADLINE = re.compile(r"[0-9]{1,16}\.[0-9]{9}")


def check_user():
    if os.getuid() == 0 or os.getuid() != os.geteuid():
        raise CompatError("일반 사용자 계정에서만 실행할 수 있습니다.")


def check_deadline(raw, clock):
    if not isinstance(raw, str) or not DEADLINE.fullmatch(raw):
        raise CompatError("실행 승인 시간 형식이 올바르지 않습니다.")
    deadline = float(raw)
    now = clock()
    # Same-host boot clock, including suspend. Allow only the original lease window;
    # this is not an authorization token against same-user CLI invocation.
    if not now < deadline <= now + APPROVAL_SECONDS + 0.001:
        raise CompatError("실행 승인이 만료되었거나 유효하지 않습니다.")
    return deadline


def launch(app_id, digest, deadline, *, catalog=None, executor=execute, clock=approval_clock):
    check_user()
    Catalog.filename(app_id)
    if not isinstance(digest, str) or not DIGEST.fullmatch(digest):
        raise CompatError("실행 계획 식별자를 확인해 주세요.")
    check_deadline(deadline, clock)
    store = Catalog() if catalog is None else catalog
    plan = store.plan(app_id)
    if plan.operation != "launch" or plan_digest(plan) != digest:
        raise CompatError("확인 이후 실행 계획이 변경되었습니다.")
    validate_plan_identity(plan)
    check_deadline(deadline, clock)
    # core.execute retains final identity, Wine prefix and environment checks.
    return executor(plan)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app_id")
    parser.add_argument("digest")
    parser.add_argument("deadline")
    args = parser.parse_args(argv)
    try:
        from apps.native.native_package import installed_bundle_guard
        with installed_bundle_guard(ROOT):
            code = launch(args.app_id, args.digest, args.deadline)
        return code if code >= 0 else 128 - code
    except (CompatError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
