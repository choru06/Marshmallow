# SPDX-License-Identifier: MIT
"""Explicit x86-64 PC guests using pinned local raw media and QEMU.

This is a separate system-emulation path, not a file/app adapter or sandbox.
"""
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass
import fcntl
import json
import os
from pathlib import Path
import platform
import shutil
import stat
import subprocess
import sys
import unicodedata

from .core import CompatError, command, command_status
from .identity import optional_fingerprint
from .resources import read_host_memory, assess_budget
from .firmware import flash_fd, check_pair
from .qcow import qcow_size, publish_image, QCOW_OPTIONS
from .tpm import state_fd, tpm_session, SOCKET_OPTION
from .qmp import monitor_options

MAX_PAYLOAD = 65536
MAX_DISK = 2 * 1024**4
KVM_GET_API_VERSION = 0xAE00


def kvm_available():
    try:
        fd = os.open("/dev/kvm", os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC | os.O_NOFOLLOW)
        try:
            return stat.S_ISCHR(os.fstat(fd).st_mode) and fcntl.ioctl(fd, KVM_GET_API_VERSION, 0) == 12
        finally:
            os.close(fd)
    except OSError:
        return False


def vm_status(lookup=shutil.which, machine=None, kvm_check=kvm_available):
    arch = (machine or platform.machine()).lower()
    return {"command": "qemu-system-x86_64", "status": command_status("qemu-system-x86_64", lookup),
            "qemu_img": command_status("qemu-img", lookup),
            "disk_formats": ["raw", "qcow2"],
            "host_architecture": arch, "guest_architecture": "x86_64",
            "kvm": "api-available" if arch in ("x86_64", "amd64") and kvm_check() else "unavailable",
            "swtpm": command_status("swtpm", lookup),
            "firmware_modes": ["bios", "uefi"],
            "tpm_adapter": "software-tpm2",
            "verification": "presence-and-api-only",
            "warning": "QEMU GTK, CPU 가상화, 게스트 부팅 및 그래픽 호환성은 실행 전 보장되지 않습니다."}


@dataclass(frozen=True)
class VMRequest:
    disk: str
    iso: str
    memory_mib: int
    vcpus: int
    accelerator: str
    writable: bool
    firmware: str = "bios"
    firmware_code: str = ""
    firmware_vars: str = ""
    tpm_state: str = ""


@dataclass(frozen=True)
class VMPlan:
    request: VMRequest
    argv: tuple
    identities: tuple

    def public(self):
        return {"request": asdict(self.request), "argv": list(self.argv),
                "tpm": {"enabled": bool(self.request.tpm_state),
                        "backend": self.identities[-2][0] if self.request.tpm_state else None,
                        "state": self.request.tpm_state,
                        "socket": "private-per-launch" if self.request.tpm_state else None},
                "verification": "not-tested",
                "memory": assess_budget(read_host_memory(), self.request.memory_mib, 512),
                "warning": "가상 디스크는 게스트가 수정합니다. 네트워크 및 호스트 공유는 연결하지 않지만 보안 격리를 보장하지 않습니다. /dev/fdset은 실행 시 선택한 파일의 고정된 FD로 연결합니다."}


def safe_path(value, suffix):
    if (not isinstance(value, str) or not os.path.isabs(value) or len(value) > 4096
            or any(unicodedata.category(ch) in ("Cc", "Cf", "Cs") for ch in value)
            or Path(value).suffix.lower() != suffix):
        raise CompatError("절대 경로의 일반 " + suffix + " 파일을 선택해 주세요.")
    return Path(value)


def disk_format(value):
    if not isinstance(value, str):
        raise CompatError("가상 디스크 경로를 확인해 주세요.")
    suffix = Path(value).suffix.lower()
    if suffix not in (".raw", ".qcow2"):
        raise CompatError("RAW 또는 QCOW2 디스크를 선택해 주세요.")
    safe_path(value, suffix)
    return suffix[1:]


def signature(path, info):
    return (str(path), info.st_dev, info.st_ino, info.st_uid, info.st_mode,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


@contextmanager
def media_fd(value, disk, expected=None):
    fmt = disk_format(value) if disk else "iso"
    path = safe_path(value, "." + fmt)
    pinned = fd = None
    try:
        if str(path.resolve(strict=True)) != str(path):
            raise CompatError("링크 또는 비정규 경로의 가상화 미디어는 지원하지 않습니다.")
        pinned = os.open(path, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
        info = os.fstat(pinned)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            raise CompatError("현재 사용자 소유의 일반 미디어 파일이 필요합니다.")
        if disk and (info.st_nlink != 1 or info.st_mode & 0o022
                     or not 104 <= info.st_size <= MAX_DISK
                     or (fmt == "raw" and (info.st_size < 1024**2 or info.st_size % 512))):
            raise CompatError("공유되지 않은 정상 크기의 RAW/QCOW2 디스크가 필요합니다.")
        if not disk and (info.st_size < 2048 or info.st_size > MAX_DISK):
            raise CompatError("ISO 파일 크기를 확인해 주세요.")
        evidence = signature(path, info)
        if expected is not None and evidence != expected:
            raise CompatError("승인한 미디어가 변경되었습니다. 다시 계획을 확인해 주세요.")
        fd = os.open(f"/proc/self/fd/{pinned}",
                     (os.O_RDWR if disk else os.O_RDONLY) | os.O_NONBLOCK | os.O_CLOEXEC)
        if signature(path, os.fstat(fd)) != evidence or optional_fingerprint(path) != evidence:
            raise CompatError("미디어 파일이 변경되었습니다.")
        if fmt == "qcow2":
            qcow_size(fd)
        elif disk:
            header = os.pread(fd, 8, 0)
            if header.startswith((b"QFI\xfb", b"KDMV", b"vhdxfile", b"\x7fELF")):
                raise CompatError("다른 이미지 형식으로 보이는 파일입니다. RAW 전용 경로를 사용하세요.")
        if signature(path, os.fstat(fd)) != evidence:
            raise CompatError("미디어 검사 중 파일이 변경되었습니다.")
        yield fd, evidence
    except (OSError, RuntimeError) as exc:
        raise CompatError("선택한 가상화 미디어를 읽거나 열 수 없습니다.") from exc
    finally:
        if fd is not None:
            os.close(fd)
        if pinned is not None:
            os.close(pinned)


def create_disk(value, size_gib):
    if os.geteuid() == 0:
        raise CompatError("관리자(root) 계정에서는 가상 디스크를 생성하지 않습니다.")
    if type(size_gib) is not int or not 1 <= size_gib <= 2048:
        raise CompatError("가상 디스크 크기는 1~2048 GiB 정수입니다.")
    fmt = disk_format(value)
    path = safe_path(value, "." + fmt)
    if fmt == "qcow2":
        return publish_image(path, fmt, ["create", "-f", fmt, "-o", QCOW_OPTIONS,
                                        "image", str(size_gib * 1024**3)], size_gib * 1024**3)
    result = publish_image(path, fmt, None, size_gib * 1024**3)
    return dict(result, warning="희소 파일입니다. 게스트가 데이터를 쓰면 호스트 저장 공간이 사용됩니다.")


def copy_disk(source, destination):
    """Offline disk-only copy. Caller must stop all guests using the disk."""
    if os.geteuid() == 0:
        raise CompatError("관리자(root) 계정에서는 가상 디스크를 복제하지 않습니다.")
    fmt = disk_format(source)
    if disk_format(destination) != fmt or source == destination:
        raise CompatError("같은 형식의 새 복구 경로를 선택해 주세요.")
    with media_fd(source, True) as (fd, evidence):
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise CompatError("사용 중인 디스크는 복제할 수 없습니다.") from exc
        result = copy_pinned_disk(source, destination, fd, evidence)
        return dict(result, disk_only=True, source=source,
                    warning="디스크만 복제했습니다. 메모리, NVRAM, TPM 상태는 포함하지 않습니다.")


def copy_pinned_disk(source, destination, fd, evidence, *, on_published=None):
    """Internal helper: caller holds exclusive disk flock for the entire copy."""
    fmt = disk_format(source)
    if disk_format(destination) != fmt or source == destination:
        raise CompatError("같은 형식의 새 복구 경로를 선택해 주세요.")
    def verify():
        if (signature(Path(source), os.fstat(fd)) != evidence
                or optional_fingerprint(source) != evidence):
            raise CompatError("복제 중 원본 디스크가 변경되었습니다. 새 파일을 등록하지 않습니다.")
    verify()
    size = qcow_size(fd) if fmt == "qcow2" else evidence[5]
    args = ["convert", "-f", fmt, "-O", fmt]
    if fmt == "qcow2":
        args += ["-o", QCOW_OPTIONS]
    args += [f"/proc/self/fd/{fd}", "image"]
    receipt_callback = {} if on_published is None else {"on_published": on_published}
    return publish_image(Path(destination), fmt, args, size,
                         source_fd=fd, verify_source=verify, **receipt_callback)


def block_node(name, number, read_only, fmt="raw"):
    node = {"driver": fmt, "node-name": name, "read-only": read_only,
            "file": {"driver": "file", "filename": f"/dev/fdset/{number}",
                     "read-only": read_only, "auto-read-only": False}}
    if fmt == "qcow2":
        node["backing"] = None
    return json.dumps(node, separators=(",", ":"))


def make_vm_plan(request, lookup=shutil.which, machine=None, kvm_check=kvm_available):
    if sys.platform != "linux" or not isinstance(request, VMRequest):
        raise CompatError("Linux 호스트용 가상화 설정이 필요합니다.")
    if (type(request.memory_mib) is not int or not 512 <= request.memory_mib <= 16384
            or type(request.vcpus) is not int or not 1 <= request.vcpus <= 16
            or request.accelerator not in ("tcg", "kvm")
            or type(request.writable) is not bool
            or not isinstance(request.disk, str) or not isinstance(request.iso, str)
            or not (request.disk or request.iso) or bool(request.disk) != request.writable):
        raise CompatError("RAM 512~16384 MiB, CPU 1~16개, 미디어 및 디스크 쓰기 승인을 확인해 주세요.")
    if (request.firmware not in ("bios", "uefi")
            or not isinstance(request.firmware_code, str) or not isinstance(request.firmware_vars, str)
            or (request.firmware == "bios" and (request.firmware_code or request.firmware_vars))
            or (request.firmware == "uefi" and not (request.firmware_code and request.firmware_vars))):
        raise CompatError("BIOS 또는 UEFI CODE/VARS 쌍을 명시적으로 선택해 주세요.")
    if (not isinstance(request.tpm_state, str)
            or (request.tpm_state and request.firmware != "uefi")):
        raise CompatError("TPM 2.0은 명시적인 UEFI 환경에만 연결할 수 있습니다.")
    status = vm_status(lookup, machine, kvm_check)
    if request.accelerator == "kvm" and status["kvm"] != "api-available":
        raise CompatError("이 호스트에서 KVM API를 사용할 수 없습니다. TCG를 명시적으로 선택할 수 있습니다.")
    binary = command("qemu-system-x86_64", lookup)
    binary_fp = optional_fingerprint(binary)
    if binary_fp is None:
        raise CompatError("QEMU 실행 파일을 확인할 수 없습니다.")
    board = ("q35,usb=off,pflash0=fwcode,pflash1=fwvars"
             if request.firmware == "uefi" else "pc,usb=off")
    argv = [binary, "-no-user-config", "-nodefaults", "-machine", board,
            "-accel", request.accelerator, "-m", str(request.memory_mib), "-smp", str(request.vcpus),
            "-nic", "none", "-display", "gtk,gl=off", "-device", "VGA",
            "-monitor", "none", "-serial", "none", "-parallel", "none"]
    identities = [binary_fp]
    if request.disk:
        with media_fd(request.disk, True) as (_, fp):
            identities.append(fp)
        argv += ["-blockdev", block_node("disk", 1, False, disk_format(request.disk)),
                 "-device", "ide-hd,drive=disk,bus=ide.0,unit=0" +
                 (",bootindex=2" if request.iso else ",bootindex=1") if request.firmware == "uefi"
                 else "ide-hd,drive=disk,bus=ide.0,unit=0"]
    if request.iso:
        with media_fd(request.iso, False) as (_, fp):
            if any(x[1:3] == fp[1:3] for x in identities):
                raise CompatError("서로 다른 미디어 파일을 선택해 주세요.")
            identities.append(fp)
        argv += ["-blockdev", block_node("iso", 2, True),
                 "-device", "ide-cd,drive=iso,bus=ide.1,unit=0" +
                 (",bootindex=1" if request.firmware == "uefi" else "")]
    if request.firmware == "uefi":
        with flash_fd(request.firmware_code) as (_, code), flash_fd(request.firmware_vars, True) as (_, variables):
            check_pair(code, variables)
            if any(fp[1:3] in (code[1:3], variables[1:3]) for fp in identities):
                raise CompatError("UEFI 파일과 다른 미디어를 구분해 주세요.")
            identities.extend((code, variables))
        argv += ["-blockdev", block_node("fwcode", 3, True),
                 "-blockdev", block_node("fwvars", 4, False)]
    else:
        argv += ["-boot", "order=c,once=d,menu=on" if request.disk and request.iso
                 else "order=c,menu=on" if request.disk else "order=d,menu=on"]
    if request.tpm_state:
        backend = command("swtpm", lookup)
        backend_fp = optional_fingerprint(backend)
        if backend_fp is None:
            raise CompatError("swtpm 실행 파일을 확인할 수 없습니다.")
        with state_fd(request.tpm_state) as (_, state):
            identities.extend((backend_fp, state))
        argv += ["-chardev", SOCKET_OPTION, "-tpmdev", "emulator,id=tpm0,chardev=chrtpm",
                 "-device", "tpm-tis,tpmdev=tpm0"]
    return VMPlan(request, tuple(argv), tuple(identities))


def _verify_launch_media(media, nvram):
    """Recheck all pinned media after the remaining launch preparations."""
    for value, fd, evidence, private in media:
        if optional_fingerprint(value) != evidence:
            raise CompatError("승인한 VM 미디어 경로가 실행 준비 중 변경되었습니다.")
    if nvram is not None:
        fd, contents = nvram
        if os.pread(fd, len(contents) + 1, 0) != contents:
            raise CompatError("NVRAM 내용이 실행 준비 중 변경되었습니다.")
    # Check every descriptor after all path observations: preparing or
    # verifying a later medium must not silently retire an earlier one.
    for value, fd, evidence, private in media:
        info = os.fstat(fd)
        if signature(Path(value), info) != evidence or (private and info.st_nlink != 1):
            raise CompatError("승인한 VM 미디어가 실행 준비 중 변경되었습니다.")


def execute_vm(plan, *, monitor_fd=None):
    if os.geteuid() == 0:
        raise CompatError("관리자(root) 계정에서는 가상 머신을 실행하지 않습니다.")
    if not isinstance(plan, VMPlan) or optional_fingerprint(plan.argv[0]) != plan.identities[0]:
        raise CompatError("QEMU 실행 파일이 변경되었습니다.")
    if plan.request.accelerator == "kvm" and vm_status()["kvm"] != "api-available":
        raise CompatError("KVM 상태가 바뀌었습니다. 자동 전환하지 않습니다.")
    with ExitStack() as stack:
        fds, options, media, index = [], [], [], 1
        for value, disk, number in ((plan.request.disk, True, 1), (plan.request.iso, False, 2)):
            if not value:
                continue
            fd, evidence = stack.enter_context(media_fd(value, disk, plan.identities[index]))
            index += 1
            if disk:
                try:
                    # Cooperating Mallow VM supervisors must not share a
                    # writable guest disk. QEMU's own image locks remain on.
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError as exc:
                    raise CompatError("가상 디스크가 사용 중이거나 잠글 수 없습니다.") from exc
                if (signature(Path(value), os.fstat(fd)) != plan.identities[index - 1]
                        or optional_fingerprint(value) != plan.identities[index - 1]):
                    raise CompatError("디스크 잠금 획득 전에 파일이 변경되었습니다. 다시 계획을 확인해 주세요.")
                if disk_format(value) == "qcow2":
                    qcow_size(fd)
            media.append((value, fd, evidence, disk))
            fds.append(fd)
            options.extend(("-add-fd", f"fd={fd},set={number}"))
        nvram = None
        if plan.request.firmware == "uefi":
            for value, writable, number in ((plan.request.firmware_code, False, 3),
                                            (plan.request.firmware_vars, True, 4)):
                fd, evidence = stack.enter_context(flash_fd(value, writable, plan.identities[index]))
                index += 1
                if writable:
                    # flash_fd bounds NVRAM below 4 MiB. Writes during flock
                    # can leave both mtime and ctime in the same clock tick.
                    contents = os.pread(fd, evidence[5] + 1, 0)
                    if len(contents) != evidence[5]:
                        raise CompatError("NVRAM 내용을 확인할 수 없습니다.")
                    nvram = (fd, contents)
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except OSError as exc:
                        raise CompatError("NVRAM이 사용 중이거나 잠글 수 없습니다.") from exc
                media.append((value, fd, evidence, writable))
                fds.append(fd)
                options.extend(("-add-fd", f"fd={fd},set={number}"))
        if optional_fingerprint(plan.argv[0]) != plan.identities[0]:
            raise CompatError("QEMU 실행 파일이 변경되었습니다.")
        argv = plan.argv
        if plan.request.tpm_state:
            # Do not start even the sidecar if media admission has expired.
            _verify_launch_media(media, nvram)
            backend, state = plan.identities[index:index + 2]
            socket = stack.enter_context(tpm_session(backend[0], plan.request.tpm_state, state, backend))
            argv = tuple("socket,id=chrtpm,path=" + socket if arg == SOCKET_OPTION else arg
                         for arg in argv)
        if monitor_fd is not None:
            options.extend(monitor_options(monitor_fd))
            fds.append(monitor_fd)
        if optional_fingerprint(plan.argv[0]) != plan.identities[0]:
            raise CompatError("QEMU 실행 파일이 변경되었습니다.")
        _verify_launch_media(media, nvram)
        try:
            result = subprocess.run((argv[0], *options, *argv[1:]),
                                    pass_fds=tuple(fds), shell=False, check=False)
        except OSError as exc:
            raise CompatError("QEMU 실행을 시작하지 못했습니다.") from exc
        return result.returncode


def vm_payload(plan):
    payload = json.dumps(asdict(plan), ensure_ascii=True, separators=(",", ":"))
    if len(payload.encode("utf-8")) > MAX_PAYLOAD:
        raise CompatError("가상 머신 실행 계획이 너무 큽니다.")
    return payload


def run_approved_vm(payload, *, monitor_fd=None):
    if not isinstance(payload, str) or len(payload.encode("utf-8")) > MAX_PAYLOAD:
        raise CompatError("가상 머신 실행 계획을 확인해 주세요.")
    try:
        data = json.loads(payload)
        if not isinstance(data, dict) or set(data) != {"request", "argv", "identities"}:
            raise ValueError("invalid approval")
        plan = make_vm_plan(VMRequest(**data["request"]))
        if json.loads(vm_payload(plan)) != data:
            raise CompatError("승인한 가상 머신 실행 계획이 바뀌었습니다.")
    except (TypeError, ValueError, KeyError, RecursionError) as exc:
        if isinstance(exc, CompatError):
            raise
        raise CompatError("가상 머신 실행 계획을 다시 확인해 주세요.") from exc
    return execute_vm(plan) if monitor_fd is None else execute_vm(plan, monitor_fd=monitor_fd)
