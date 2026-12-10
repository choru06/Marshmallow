# SPDX-License-Identifier: MIT
"""Detached VM supervisor with a private inherited QMP channel."""
import os
from pathlib import Path
import subprocess
import sys

from apps.compat.core import CompatError
from apps.compat.vm import run_approved_vm, vm_payload
from apps.compat.qmp import QMPClient, QMPError, open_channel, monitor_options
from .native_package import installed_bundle_guard


class ManagedVM:
    def __init__(self, process, channel):
        self.process = process
        self.client = QMPClient(channel, startup_timeout=15.0)

    def poll(self):
        code = self.process.poll()
        if code is not None:
            self.detach()
        return code

    def control(self, action):
        if self.poll() is not None:
            raise QMPError("가상 머신 호출이 종료되었습니다.")
        return self.client.action(action)

    def detach(self):
        # Closing the control channel never signals or stops the guest.
        self.client.close()


def start_vm(plan):
    if os.geteuid() == 0:
        raise CompatError("관리자(root) 계정에서는 가상 머신을 실행하지 않습니다.")
    root = Path(__file__).resolve().parents[2]
    payload = vm_payload(plan)
    client, listener = open_channel()
    try:
        fd = listener.fileno()
        # Complete fallible QMP setup before launching a detached supervisor.
        # Once Popen succeeds, retain its handle without another setup step.
        managed = ManagedVM(None, client)
        managed.process = subprocess.Popen(
            [sys.executable, "-E", "-s", "-B", "-m", "apps.native.compat_vm", payload, str(fd)],
            cwd=str(root), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, shell=False, start_new_session=True, pass_fds=(fd,))
        return managed
    except BaseException:
        client.close()
        raise
    finally:
        listener.close()


def main():
    if len(sys.argv) not in (2, 3) or os.geteuid() == 0:
        return 2
    fd = None
    try:
        if len(sys.argv) == 3:
            fd = int(sys.argv[2])
            monitor_options(fd)
        with installed_bundle_guard(Path(__file__).resolve().parents[2]):
            code = run_approved_vm(sys.argv[1], monitor_fd=fd)
    except (OSError, ValueError, RuntimeError):
        return 2
    finally:
        if fd is not None and fd >= 3:
            try:
                os.close(fd)
            except OSError:
                pass
    return code if code >= 0 else 128 - code


if __name__ == "__main__":
    raise SystemExit(main())
