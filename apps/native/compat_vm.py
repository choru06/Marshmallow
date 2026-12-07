# SPDX-License-Identifier: MIT
"""Detached VM supervisor for an explicitly approved native UI plan."""
import os
from pathlib import Path
import subprocess
import sys

from apps.compat.core import CompatError
from apps.compat.vm import run_approved_vm, vm_payload
from .native_package import installed_bundle_guard


def start_vm(plan):
    if os.geteuid() == 0:
        raise CompatError("관리자(root) 계정에서는 가상 머신을 실행하지 않습니다.")
    root = Path(__file__).resolve().parents[2]
    return subprocess.Popen(
        [sys.executable, "-E", "-s", "-B", "-m", "apps.native.compat_vm", vm_payload(plan)],
        cwd=str(root), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, shell=False, start_new_session=True)


def main():
    if len(sys.argv) != 2 or os.geteuid() == 0:
        return 2
    try:
        with installed_bundle_guard(Path(__file__).resolve().parents[2]):
            code = run_approved_vm(sys.argv[1])
    except (OSError, ValueError, RuntimeError):
        return 2
    return code if code >= 0 else 128 - code


if __name__ == "__main__":
    raise SystemExit(main())
