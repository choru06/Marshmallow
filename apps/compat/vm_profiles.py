# SPDX-License-Identifier: MIT
"""User-owned persistent VM configuration; never stores executable argv."""
from dataclasses import asdict
import json
import os
from pathlib import Path
import stat
import unicodedata
import uuid

from .catalog import Catalog, MAX_RECORD, MAX_APPS, name_value, strict_object, default_root
from .core import CompatError
from .vm import VMRequest, make_vm_plan, safe_path, disk_format
from .firmware import flash_path
from .tpm import state_path


def profile_root():
    return default_root().with_name("marshmallow-compat-vms")


def profile_name(value):
    name = name_value(value)
    if any(unicodedata.category(ch) in ("Cc", "Cf", "Cs") for ch in name):
        raise CompatError("가상 머신 이름에 제어 문자를 사용할 수 없습니다.")
    return name


def evidence(plan):
    # Guest writes legitimately change mtime/ctime. The persistent disk
    # identity is path, device, inode, owner, mode and size. The fresh
    # launch approval still includes the *full* fingerprint.
    i = 1
    disk = iso = None
    if plan.request.disk:
        disk = list(plan.identities[i][:5 if disk_format(plan.request.disk) == "qcow2" else 6])
        i += 1
    if plan.request.iso:
        iso = list(plan.identities[i])
        i += 1
    code = variables = None
    if plan.request.firmware == "uefi":
        code = list(plan.identities[i])
        variables = list(plan.identities[i + 1][:6])
    tpm = list(plan.identities[-1][:5]) if plan.request.tpm_state else None
    return disk, iso, code, variables, tpm


def check_identity(value, path, size):
    if not path:
        return value is None
    return (isinstance(value, list) and len(value) == size
            and value[0] == path and all(type(v) is int for v in value[1:]))


def check_record(record, profile_id):
    fields = {"version", "id", "name", "request", "disk_identity", "iso_identity"}
    if isinstance(record, dict) and record.get("version") in (2, 3):
        fields |= {"code_identity", "vars_identity"}
        if record.get("version") == 3:
            fields |= {"tpm_identity"}
    if (not isinstance(record, dict) or set(record) != fields
            or type(record["version"]) is not int or record["version"] not in (1, 2, 3)
            or record["id"] != profile_id):
        raise CompatError("가상 머신 등록 형식을 확인해 주세요.")
    profile_name(record["name"])
    try:
        req = VMRequest(**record["request"])
    except (TypeError, ValueError) as exc:
        raise CompatError("가상 머신 설정 형식이 올바르지 않습니다.") from exc
    if (not isinstance(req.disk, str) or not isinstance(req.iso, str)
            or not (req.disk or req.iso)
            or type(req.writable) is not bool or req.writable != bool(req.disk)
            or type(req.memory_mib) is not int or not 512 <= req.memory_mib <= 16384
            or type(req.vcpus) is not int or not 1 <= req.vcpus <= 16
            or req.accelerator not in ("tcg", "kvm")
            or not check_identity(record["disk_identity"], req.disk,
                                  5 if req.disk and disk_format(req.disk) == "qcow2" else 6)
            or not check_identity(record["iso_identity"], req.iso, 8)):
        raise CompatError("가상 머신 설정 또는 미디어 식별 정보를 확인해 주세요.")
    if req.disk:
        disk_format(req.disk)
    if req.iso:
        safe_path(req.iso, ".iso")
    if (req.firmware not in ("bios", "uefi")
            or not isinstance(req.firmware_code, str) or not isinstance(req.firmware_vars, str)
            or (req.firmware == "bios" and (req.firmware_code or req.firmware_vars))
            or (req.firmware == "uefi" and (record["version"] not in (2, 3)
                or not req.firmware_code or not req.firmware_vars))):
        raise CompatError("저장한 펌웨어 설정이 올바르지 않습니다.")
    if record["version"] in (2, 3) and (not check_identity(record["code_identity"], req.firmware_code, 8)
                                   or not check_identity(record["vars_identity"], req.firmware_vars, 6)):
        raise CompatError("저장한 펌웨어 식별 정보를 확인해 주세요.")
    if req.firmware == "uefi":
        flash_path(req.firmware_code)
        flash_path(req.firmware_vars)
    if (not isinstance(req.tpm_state, str) or (req.tpm_state and
            (req.firmware != "uefi" or record["version"] != 3))
            or not check_identity(record.get("tpm_identity"), req.tpm_state, 5)):
        raise CompatError("저장한 TPM 상태를 확인해 주세요.")
    if req.tpm_state:
        state_path(req.tpm_state)
    return record


class VMProfiles:
    """Reuse the catalog's private directory/ID/locking helpers, not app schema."""

    def __init__(self, root=None, planner=make_vm_plan):
        self.root = Path(root) if root is not None else profile_root()
        if not self.root.is_absolute():
            raise CompatError("가상 머신 등록 경로는 절대 경로여야 합니다.")
        self.storage = Catalog(self.root)
        self.planner = planner

    def read(self, fd, profile_id):
        return self._read_record(fd, profile_id)[0]

    def _read_record(self, fd, profile_id):
        name = self.storage.filename(profile_id)
        pinned = None
        try:
            self.storage._check_root(fd)
            pinned = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
            info = os.fstat(pinned)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_mode & 0o077 or info.st_nlink != 1 or info.st_size > MAX_RECORD):
                raise CompatError("가상 머신 등록 파일을 안전하게 읽을 수 없습니다.")
            stamp = self.storage._record_stamp(info)
            child = os.open(f"/proc/self/fd/{pinned}", os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
            with os.fdopen(child, "rb") as stream:
                if self.storage._record_stamp(os.fstat(stream.fileno())) != stamp:
                    raise CompatError("가상 머신 등록 정보가 변경되었습니다.")
                raw = stream.read(info.st_size + 1)
                if (len(raw) != info.st_size
                        or self.storage._record_stamp(os.fstat(stream.fileno())) != stamp
                        or self.storage._record_stamp(os.stat(name, dir_fd=fd, follow_symlinks=False)) != stamp):
                    raise CompatError("가상 머신 등록 정보가 변경되었습니다.")
            record = check_record(json.loads(raw, object_pairs_hook=strict_object), profile_id)
            self._check_record_binding(fd, name, stamp)
            return record, stamp
        except (OSError, UnicodeError, ValueError, RecursionError) as exc:
            if isinstance(exc, CompatError):
                raise
            raise CompatError("가상 머신 등록 정보를 읽을 수 없습니다.") from exc
        finally:
            if pinned is not None:
                os.close(pinned)

    def _check_record_binding(self, fd, name, stamp):
        self.storage._check_root(fd)
        try:
            current = self.storage._record_stamp(os.stat(name, dir_fd=fd, follow_symlinks=False))
        except OSError as exc:
            raise CompatError("가상 머신 등록 정보가 변경되었습니다.") from exc
        if current != stamp:
            raise CompatError("가상 머신 등록 정보가 변경되었습니다.")

    @staticmethod
    def public(record):
        return {"id": record["id"], "name": record["name"],
                "request": asdict(VMRequest(**record["request"]))}

    def list(self):
        fd = self.storage.open_dir()
        if fd is None:
            return {"profiles": [], "invalid_count": 0}
        try:
            rows, invalid = [], 0
            for profile_id in self.storage.entries(fd):
                try:
                    rows.append(self.public(self.read(fd, profile_id)))
                except CompatError:
                    invalid += 1
            self.storage._check_root(fd)
            return {"profiles": sorted(rows, key=lambda row: (row["name"].casefold(), row["id"])),
                    "invalid_count": invalid}
        finally:
            os.close(fd)

    def add(self, name, request):
        name = profile_name(name)
        plan = self.planner(request)
        disk, iso, code, variables, tpm = evidence(plan)
        profile_id = uuid.uuid4().hex
        record = check_record({"version": 3, "id": profile_id, "name": name,
                               "request": asdict(plan.request), "disk_identity": disk,
                               "iso_identity": iso, "code_identity": code,
                               "vars_identity": variables, "tpm_identity": tpm}, profile_id)
        raw = json.dumps(record, ensure_ascii=False).encode("utf-8")
        if len(raw) > MAX_RECORD:
            raise CompatError("가상 머신 등록 정보가 너무 큽니다.")
        fd = self.storage.open_dir(create=True)
        temp = ".tmp-" + uuid.uuid4().hex
        created = False
        try:
            self.storage.lock_write(fd)
            if len(self.storage.entries(fd)) >= MAX_APPS:
                raise CompatError("가상 머신 등록 수가 한도에 도달했습니다.")
            child = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                            0o600, dir_fd=fd)
            created = True
            with os.fdopen(child, "wb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.link(temp, self.storage.filename(profile_id), src_dir_fd=fd, dst_dir_fd=fd,
                    follow_symlinks=False)
            os.unlink(temp, dir_fd=fd)
            created = False
            os.fsync(fd)
            return self.public(record)
        except OSError as exc:
            raise CompatError("가상 머신 설정을 저장하지 못했습니다.") from exc
        finally:
            if created:
                try:
                    os.unlink(temp, dir_fd=fd)
                except OSError:
                    pass
            os.close(fd)

    def plan(self, profile_id):
        self.storage.filename(profile_id)
        fd = self.storage.open_dir()
        if fd is None:
            raise CompatError("등록된 가상 머신이 없습니다.")
        try:
            record, stamp = self._read_record(fd, profile_id)
            plan = self.planner(VMRequest(**record["request"]))
            if self._read_record(fd, profile_id) != (record, stamp):
                raise CompatError("가상 머신 설정이 변경되었습니다.")
            disk, iso, code, variables, tpm = evidence(plan)
            if (disk != record["disk_identity"] or iso != record["iso_identity"]
                    or code != record.get("code_identity") or variables != record.get("vars_identity")
                    or tpm != record.get("tpm_identity")):
                raise CompatError("등록한 가상 디스크 또는 ISO가 변경되었습니다. 확인 후 새로 등록해 주세요.")
            self._check_record_binding(fd, self.storage.filename(profile_id), stamp)
            return plan
        finally:
            os.close(fd)

    def remove(self, profile_id):
        name = self.storage.filename(profile_id)
        fd = self.storage.open_dir()
        if fd is None:
            raise CompatError("등록된 가상 머신이 없습니다.")
        try:
            self.storage.lock_write(fd)
            _, stamp = self._read_record(fd, profile_id)
            self._check_record_binding(fd, name, stamp)
            os.unlink(name, dir_fd=fd)
            os.fsync(fd)
            self.storage._check_root(fd)
            try:
                os.stat(name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                raise CompatError("가상 머신 등록 해제 결과를 확인하지 못했습니다.")
        except OSError as exc:
            raise CompatError("가상 머신 등록 해제를 완료하지 못했습니다.") from exc
        finally:
            os.close(fd)
        return {"id": profile_id, "removed": True, "media_removed": False}
