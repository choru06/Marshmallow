# SPDX-License-Identifier: MIT
"""Explicit local application registry. No app installation or background scan."""
from dataclasses import replace
import fcntl
import hmac
import json
import os
from pathlib import Path
import re
import stat
import uuid

from .core import (CompatError, FILE_ENGINES, SCOPED_ENGINES, QEMU_ELF, make_plan,
                   scoped_target, strict_object, validate_plan_identity)
from .identity import optional_fingerprint
from .recipes import WineRecipe, apply_recipe
from .experience import History, plan_digest
from .launch_profile import (LaunchProfile, SUPPORTED, capture, profile_digest,
                             profile_record, profiled_plan)

ID = re.compile(r"[0-9a-f]{32}")
MAX_RECORD = 32768
MAX_APPS = 4096
ENGINES = FILE_ENGINES | SCOPED_ENGINES | {"android", "flatpak", "flatpak-user", "flatpak-system", "snap", "steam", "scummvm"}


def default_root():
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    if not base.is_absolute():
        raise CompatError("XDG_DATA_HOME은 절대 경로여야 합니다.")
    return base / "marshmallow-compat-apps"


def name_value(name):
    if not isinstance(name, str) or not 0 < len(name.strip()) <= 120 or any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise CompatError("앱 이름을 확인해 주세요.")
    return name.strip()


def revision_of(record):
    # The immutable v1 ID serves as the initial compare-and-swap revision.
    return record.get("revision", record["id"])


def check_record(record, app_id):
    fields = {"version", "id", "name", "engine", "target", "prefix", "file_identity", "prefix_identity"}
    if isinstance(record, dict) and type(record.get("version")) is int and record["version"] == 2:
        fields |= {"revision", "recipe"}
    if isinstance(record, dict) and type(record.get("version")) is int and record["version"] == 3:
        fields |= {"sysroot", "sysroot_identity"}
    if isinstance(record, dict) and type(record.get("version")) is int and record["version"] == 4:
        fields |= {"profile", "profile_digest"}
        if record.get("engine") == "wine":
            fields |= {"revision", "recipe"}
        if "sysroot" in record or "sysroot_identity" in record:
            fields |= {"sysroot", "sysroot_identity"}
    if (not isinstance(record, dict) or set(record) != fields or type(record["version"]) is not int
            or record["version"] not in (1, 2, 3, 4) or record["id"] != app_id
            or not isinstance(record["engine"], str) or record["engine"] not in ENGINES
            or not isinstance(record["target"], str) or not 0 < len(record["target"]) <= 4096 or "\0" in record["target"]):
        raise CompatError("저장된 앱 정보 형식이 올바르지 않습니다.")
    name_value(record["name"])
    if record["engine"] in SCOPED_ENGINES:
        scoped_target(record["engine"], record["target"])
    if "recipe" in record:
        if (record["engine"] != "wine" or not isinstance(record["revision"], str)
                or not ID.fullmatch(record["revision"])):
            raise CompatError("Wine 레시피의 리비전 정보가 올바르지 않습니다.")
        WineRecipe.parse(record["recipe"])
    if record["version"] == 4:
        profile = LaunchProfile.parse(record["profile"])
        if (profile == LaunchProfile() or record["engine"] not in SUPPORTED
                or (profile.venv is not None and record["engine"] != "python")
                or not isinstance(record["profile_digest"], str)
                or not re.fullmatch(r"[0-9a-f]{64}", record["profile_digest"])):
            raise CompatError("저장된 실행 설정이 올바르지 않습니다.")
    if "sysroot" in record:
        root, identity = record["sysroot"], record["sysroot_identity"]
        if (record["engine"] not in QEMU_ELF or not isinstance(root, str)
                or not os.path.isabs(root) or root == "/" or len(root) > 4096 or "\0" in root
                or not isinstance(identity, list) or len(identity) != 5 or identity[0] != root
                or any(type(value) is not int for value in identity[1:])):
            raise CompatError("등록된 게스트 sysroot 정보가 올바르지 않습니다.")
    if record["engine"] == "wine":
        if not isinstance(record["prefix"], str) or not os.path.isabs(record["prefix"]) or len(record["prefix"]) > 4096 or "\0" in record["prefix"]:
            raise CompatError("저장된 Wine prefix가 올바르지 않습니다.")
    elif record["prefix"] is not None:
        raise CompatError("저장된 실행 환경이 올바르지 않습니다.")
    prefix_identity = record["prefix_identity"]
    if record["engine"] == "wine":
        if (not isinstance(prefix_identity, list) or len(prefix_identity) != 5
                or prefix_identity[0] != record["prefix"] or any(type(x) is not int for x in prefix_identity[1:])):
            raise CompatError("저장된 Wine prefix 식별 정보가 올바르지 않습니다.")
    elif prefix_identity is not None:
        raise CompatError("저장된 Wine prefix 식별 정보가 올바르지 않습니다.")
    identity = record["file_identity"]
    if record["engine"] in FILE_ENGINES:
        if (not os.path.isabs(record["target"]) or not isinstance(identity, list) or len(identity) != 8
                or identity[0] != record["target"] or any(type(x) is not int for x in identity[1:])):
            raise CompatError("저장된 파일 식별 정보가 올바르지 않습니다.")
    elif identity is not None:
        raise CompatError("저장된 파일 식별 정보가 올바르지 않습니다.")
    return record


class Catalog:
    def __init__(self, root=None, planner=make_plan):
        self.root = Path(root) if root is not None else default_root()
        self.planner = planner

    def open_dir(self, create=False):
        try:
            if create:
                self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
            info = os.fstat(fd)
            if info.st_uid != os.getuid() or info.st_mode & 0o077:
                os.close(fd)
                raise CompatError("앱 등록 폴더는 현재 사용자 전용(0700)이어야 합니다.")
            return fd
        except FileNotFoundError:
            if not create:
                return None
            raise CompatError("앱 등록 폴더를 만들 수 없습니다.")
        except OSError as exc:
            raise CompatError("앱 등록 폴더를 열 수 없습니다.") from exc

    @staticmethod
    def filename(app_id):
        if not isinstance(app_id, str) or not ID.fullmatch(app_id):
            raise CompatError("앱 등록 ID를 확인해 주세요.")
        return app_id + ".json"

    def _check_root(self, fd):
        try:
            current = self.root.lstat()
            if (not os.path.samestat(os.fstat(fd), current)
                    or not stat.S_ISDIR(current.st_mode) or current.st_uid != os.getuid()
                    or current.st_mode & 0o077):
                raise OSError("registry directory changed")
        except OSError as exc:
            raise CompatError("앱 등록 폴더가 바뀌었습니다. 다시 확인해 주세요.") from exc

    @staticmethod
    def _record_stamp(info):
        # Match identity.fingerprint's fields, plus the private-file link count.
        return (info.st_dev, info.st_ino, info.st_uid, info.st_mode, info.st_size,
                info.st_mtime_ns, info.st_ctime_ns, info.st_nlink)

    @staticmethod
    def read(fd, app_id):
        return Catalog._read_record(fd, app_id)[0]

    @staticmethod
    def _read_record(fd, app_id):
        try:
            name = Catalog.filename(app_id)
            # Inspect the inode without opening a device, FIFO or symlink.
            pinned = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
            try:
                info = os.fstat(pinned)
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                        or info.st_mode & 0o077 or info.st_nlink != 1 or info.st_size > MAX_RECORD):
                    raise CompatError("등록 파일을 안전하게 읽을 수 없습니다.")
                stamp = Catalog._record_stamp(info)
                child = os.open(f"/proc/self/fd/{pinned}", os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
                with os.fdopen(child, "rb") as stream:
                    if Catalog._record_stamp(os.fstat(stream.fileno())) != stamp:
                        raise CompatError("저장된 앱 정보가 바뀌었습니다.")
                    # A changed size is a rejected observation, not a reason
                    # to allocate the whole limit for every small record.
                    raw = stream.read(info.st_size + 1)
                    if (len(raw) != info.st_size
                            or Catalog._record_stamp(os.fstat(stream.fileno())) != stamp
                            or Catalog._record_stamp(os.stat(name, dir_fd=fd, follow_symlinks=False)) != stamp):
                        raise CompatError("저장된 앱 정보가 바뀌었습니다.")
                return check_record(json.loads(raw, object_pairs_hook=strict_object), app_id), stamp
            finally:
                os.close(pinned)
        except (OSError, UnicodeError, ValueError, RecursionError) as exc:
            if isinstance(exc, CompatError):
                raise
            raise CompatError("등록된 앱을 읽을 수 없습니다.") from exc

    def _snapshot(self, fd, app_id):
        record, stamp = self._read_record(fd, app_id)
        path = self.root / self.filename(app_id)
        identity = optional_fingerprint(path)
        self._check_root(fd)
        # Bind path-based approval to the inode read through the pinned directory.
        if identity is None or identity[1:] != stamp[:-1]:
            raise CompatError("앱 등록 정보가 변경되었습니다. 다시 확인해 주세요.")
        return record, identity

    @staticmethod
    def entries(fd):
        # Bound directory enumeration without materializing an unbounded list.
        ids = []
        with os.scandir(fd) as entries:
            for count, entry in enumerate(entries, 1):
                if count > MAX_APPS * 2:
                    raise CompatError("앱 등록 폴더 항목 수가 한도를 초과했습니다.")
                if entry.name.endswith(".json") and ID.fullmatch(entry.name[:-5]):
                    ids.append(entry.name[:-5])
        if len(ids) > MAX_APPS:
            raise CompatError("앱 등록 수가 한도를 초과했습니다.")
        return sorted(ids)

    def list(self):
        fd = self.open_dir()
        if fd is None:
            return {"apps": [], "invalid_count": 0}
        try:
            apps, invalid = [], 0
            for app_id in self.entries(fd):
                try:
                    record = self.read(fd, app_id)
                    apps.append({key: record[key] for key in ("id", "name", "engine")})
                except CompatError:
                    invalid += 1
            self._check_root(fd)
            # UI listing excludes local file paths and prefix details.
            return {"apps": sorted(apps, key=lambda x: (x["name"].casefold(), x["id"])),
                    "invalid_count": invalid}
        finally:
            os.close(fd)

    def _build_record(self, app_id, name, engine, target, prefix=None, *,
                      expected_file_identity=None, expected_prefix_identity=None, sysroot=None, profile=None):
        name = name_value(name)
        plan = profiled_plan(self.planner, engine, target, prefix, sysroot=sysroot, profile=profile)
        if plan.operation != "launch" or plan.engine not in ENGINES:
            raise CompatError("설치 작업은 앱으로 등록하지 않습니다. 설치 후 앱을 등록해 주세요.")
        validate_plan_identity(plan)
        prefix_identity = None
        if plan.engine == "wine":
            prefix_path = dict(plan.environment).get("WINEPREFIX")
            prefix_identity = next((fp for path, directory, fp in plan.identities if directory and path == prefix_path), None)
            if prefix_identity is None:
                raise CompatError("Wine prefix 식별 정보를 확인하지 못했습니다.")
            prefix_identity = list(prefix_identity)
        if plan.engine in FILE_ENGINES:
            target = plan.argv[-1]
            identity = next((fp for path, directory, fp in plan.identities if not directory and path == target), None)
            if identity is None:
                raise CompatError("실행 파일 식별 정보를 확인하지 못했습니다.")
            # Preserve the canonical file path and fingerprint.
            target = identity[0]
            identity = list(identity)
        elif plan.engine in SCOPED_ENGINES:
            # Both environment and program are part of the registered identity.
            # Revalidate the original selector rather than storing argv[-1].
            target = "/".join(scoped_target(plan.engine, target))
            identity = None
        else:
            target, identity = plan.argv[-1], None
        if ((expected_file_identity is not None and identity != list(expected_file_identity))
                or (expected_prefix_identity is not None and prefix_identity != list(expected_prefix_identity))):
            raise CompatError("탐색한 파일이나 환경이 변경되었습니다. 다시 확인해 주세요.")
        record = {"version": 1, "id": app_id, "name": name, "engine": plan.engine,
                  "target": target, "prefix": dict(plan.environment).get("WINEPREFIX"),
                  "file_identity": identity, "prefix_identity": prefix_identity}
        if sysroot is not None:
            root = dict(plan.environment).get("QEMU_LD_PREFIX")
            root_fp = next((fp for p, directory, fp in plan.identities if directory and p == root), None)
            if plan.engine not in QEMU_ELF or root_fp is None:
                raise CompatError("게스트 sysroot 식별 정보를 확인하지 못했습니다.")
            record.update(version=3, sysroot=root, sysroot_identity=list(root_fp))
        if profile is not None and LaunchProfile.parse(profile) != LaunchProfile():
            value, digest = profile_record(plan)
            record.update(version=4, profile=value, profile_digest=digest)
            if plan.engine == "wine":
                record.update(revision=app_id, recipe=WineRecipe().public())
        record = check_record(record, app_id)
        return record, plan

    def add(self, name, engine, target, prefix=None, *, reuse_existing=False,
            expected_file_identity=None, expected_prefix_identity=None, sysroot=None, profile=None):
        app_id = uuid.uuid4().hex
        record, plan = self._build_record(app_id, name, engine, target, prefix,
                                          expected_file_identity=expected_file_identity,
                                          expected_prefix_identity=expected_prefix_identity, sysroot=sysroot, profile=profile)
        name = record["name"]
        raw = json.dumps(record, ensure_ascii=False).encode("utf-8")
        if len(raw) > MAX_RECORD:
            raise CompatError("등록 정보가 너무 큽니다.")
        fd = self.open_dir(create=True)
        try:
            self.lock_write(fd)
            ids = self.entries(fd)
            if reuse_existing:
                for existing_id in ids:
                    try:
                        existing = self.read(fd, existing_id)
                    except CompatError:
                        continue
                    if all(existing.get(k) == record.get(k) for k in ("engine", "target", "prefix",
                                                              "file_identity", "prefix_identity", "sysroot", "sysroot_identity",
                                                              "profile", "profile_digest")):
                        self._check_root(fd)
                        validate_plan_identity(plan)
                        return {"id": existing_id, "name": existing["name"],
                                "engine": existing["engine"], "existing": True}
            if len(ids) >= MAX_APPS:
                raise CompatError("앱 등록 수가 한도에 도달했습니다.")
            self._publish_new_record(fd, self.filename(app_id), raw,
                                     validate=lambda: validate_plan_identity(plan))
            return {"id": app_id, "name": name, "engine": plan.engine}
        except OSError as exc:
            raise CompatError("앱 등록을 완료하지 못했습니다. 목록을 다시 확인해 주세요.") from exc
        finally:
            os.close(fd)

    def _publish_new_record(self, fd, name, raw, *, validate=lambda: None):
        """Publish only the record written under this directory's writer lock."""
        temp = ".tmp-" + uuid.uuid4().hex
        child = os.open(temp, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                        0o600, dir_fd=fd)
        removed = False
        try:
            with os.fdopen(child, "wb", closefd=False) as stream:
                stream.write(raw)
                stream.flush()
                written = self._record_stamp(os.fstat(child))
                os.fsync(child)
            self._check_root(fd)
            validate()
            if (self._record_stamp(os.fstat(child)) != written or written[-1] != 1
                    or self._record_stamp(os.stat(temp, dir_fd=fd, follow_symlinks=False)) != written):
                raise CompatError("등록 임시 파일이 변경되었습니다.")
            # Link the approved inode, not a replaceable temporary pathname.
            os.link(f"/proc/self/fd/{child}", name, dst_dir_fd=fd, follow_symlinks=True)
            linked = self._record_stamp(os.fstat(child))
            if (linked[:6] != written[:6] or linked[-1] != 2
                    or self._record_stamp(os.stat(temp, dir_fd=fd, follow_symlinks=False)) != linked):
                raise CompatError("등록 임시 파일이 변경되었습니다.")
            os.unlink(temp, dir_fd=fd)
            removed = True
            receipt = self._record_stamp(os.fstat(child))
            os.fsync(fd)
            if (receipt[:6] != written[:6] or receipt[-1] != 1
                    or os.pread(child, len(raw) + 1, 0) != raw
                    or self._record_stamp(os.fstat(child)) != receipt
                    or self._record_stamp(os.stat(name, dir_fd=fd, follow_symlinks=False)) != receipt):
                raise CompatError("등록된 파일의 저장 결과를 확인하지 못했습니다.")
            self._check_root(fd)
        finally:
            try:
                if not removed:
                    # Clean only our own stage; retain any replacement.
                    try:
                        if os.path.samestat(os.fstat(child), os.stat(temp, dir_fd=fd, follow_symlinks=False)):
                            os.unlink(temp, dir_fd=fd)
                    except OSError:
                        pass
            finally:
                os.close(child)

    @staticmethod
    def lock_write(fd):
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise CompatError("다른 앱 등록 변경이 진행 중입니다. 다시 확인해 주세요.") from exc

    def recipe(self, app_id):
        self.filename(app_id)
        fd = self.open_dir()
        if fd is None:
            raise CompatError("등록된 앱이 없습니다.")
        try:
            record, _ = self._snapshot(fd, app_id)
            if record["engine"] != "wine":
                raise CompatError("Wine 앱만 레시피를 설정할 수 있습니다.")
            return {"id": app_id, "revision": revision_of(record),
                    "recipe": record.get("recipe", WineRecipe().public()),
                    "verification": "configuration-only"}
        finally:
            os.close(fd)

    def _replace_record(self, fd, name, raw, *, validate):
        """Verify the staged inode and the installed result under the writer lock."""
        temp = ".tmp-" + uuid.uuid4().hex
        child = os.open(temp, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                        0o600, dir_fd=fd)
        published = False
        try:
            with os.fdopen(child, "wb", closefd=False) as stream:
                stream.write(raw)
                stream.flush()
                written = self._record_stamp(os.fstat(child))
                os.fsync(child)
            validate()
            self._check_root(fd)
            if (written[-1] != 1 or self._record_stamp(os.fstat(child)) != written
                    or self._record_stamp(os.stat(temp, dir_fd=fd, follow_symlinks=False)) != written
                    or os.pread(child, len(raw) + 1, 0) != raw):
                raise CompatError("등록 임시 파일이 변경되었습니다.")
            # The lock serializes cooperating writers, not external same-uid mutation.
            os.replace(temp, name, src_dir_fd=fd, dst_dir_fd=fd)
            published = True
            receipt = self._record_stamp(os.fstat(child))
            os.fsync(fd)
            if (receipt[:6] != written[:6] or receipt[-1] != 1
                    or os.pread(child, len(raw) + 1, 0) != raw
                    or self._record_stamp(os.fstat(child)) != receipt
                    or self._record_stamp(os.stat(name, dir_fd=fd, follow_symlinks=False)) != receipt):
                raise CompatError("등록된 파일의 저장 결과를 확인하지 못했습니다.")
            self._check_root(fd)
        except (OSError, CompatError) as exc:
            if published:
                raise CompatError("등록은 교체되었으나 저장 완료를 확인하지 못했습니다. 다시 조회해 주세요.") from exc
            raise
        finally:
            try:
                if not published:
                    # Never unlink a replacement temporary entry.
                    try:
                        if os.path.samestat(os.fstat(child), os.stat(temp, dir_fd=fd, follow_symlinks=False)):
                            os.unlink(temp, dir_fd=fd)
                    except OSError:
                        pass
            finally:
                os.close(child)

    def configure(self, app_id, expected_revision, recipe):
        name = self.filename(app_id)
        if not isinstance(expected_revision, str) or not ID.fullmatch(expected_revision):
            raise CompatError("현재 앱 레시피 리비전을 확인해 주세요.")
        recipe = WineRecipe.parse(recipe).public()
        fd = self.open_dir()
        if fd is None:
            raise CompatError("등록된 앱이 없습니다.")
        try:
            self.lock_write(fd)
            record, before = self._snapshot(fd, app_id)
            if record["engine"] != "wine":
                raise CompatError("Wine 앱만 레시피를 설정할 수 있습니다.")
            if revision_of(record) != expected_revision:
                raise CompatError("레시피가 변경되었습니다. 다시 조회한 뒤 설정해 주세요.")
            if recipe == record.get("recipe", WineRecipe().public()):
                return {"id": app_id, "revision": expected_revision, "recipe": recipe, "changed": False}
            # Preserve registration target and identity evidence verbatim.
            updated = dict(record, version=4 if "profile" in record else 2,
                           revision=uuid.uuid4().hex, recipe=recipe)
            check_record(updated, app_id)
            raw = json.dumps(updated, ensure_ascii=False).encode("utf-8")
            if len(raw) > MAX_RECORD:
                raise CompatError("등록 정보가 너무 큽니다.")
            def validate():
                if self._snapshot(fd, app_id) != (record, before):
                    raise CompatError("저장된 앱 정보가 바뀌었습니다.")
            self._replace_record(fd, name, raw, validate=validate)
            return {"id": app_id, "revision": updated["revision"], "recipe": recipe, "changed": True}
        except OSError as exc:
            raise CompatError("레시피 저장을 완료하지 못했습니다. 현재 정보를 다시 확인해 주세요.") from exc
        finally:
            os.close(fd)

    @staticmethod
    def _repair_fields(record):
        return {key: record.get(key) for key in ("engine", "target", "prefix", "sysroot", "profile")}

    @staticmethod
    def _identity_checks(record):
        checks = {}
        for key, identity_key, directory in (("target", "file_identity", False),
                                              ("prefix", "prefix_identity", True),
                                              ("sysroot", "sysroot_identity", True)):
            expected = record.get(identity_key)
            if expected is None:
                checks[key] = "not-applicable"
                continue
            current = optional_fingerprint(record[key], directory=directory)
            checks[key] = ("missing-or-unreadable" if current is None else
                           "matched" if current == tuple(expected) else "changed")
        if "profile" in record:
            try:
                value, rows = capture(record["engine"], LaunchProfile.parse(record["profile"]))
                checks["profile"] = ("matched" if value.public() == record["profile"]
                                     and profile_digest(rows) == record["profile_digest"] else "changed")
            except CompatError:
                checks["profile"] = "missing-or-unreadable"
        return checks

    def audit(self):
        """Explicit bounded metadata audit; never start or probe a runtime."""
        counts = {"matched": 0, "needs-repair": 0, "invalid": 0}
        apps = []
        fd = self.open_dir()
        if fd is not None:
            try:
                for app_id in self.entries(fd):
                    try:
                        record, before = self._snapshot(fd, app_id)
                        checks = self._identity_checks(record)
                        if self._snapshot(fd, app_id) != (record, before):
                            raise CompatError("앱 등록 정보가 변경되었습니다.")
                    except CompatError:
                        counts["invalid"] += 1
                        continue
                    status = "matched" if all(x in ("matched", "not-applicable") for x in checks.values()) else "needs-repair"
                    counts[status] += 1
                    apps.append({"id": app_id, "name": record["name"], "engine": record["engine"],
                                 "status": status, "checks": checks})
                self._check_root(fd)
            finally:
                os.close(fd)
        return {"apps": sorted(apps, key=lambda x: (x["name"].casefold(), x["id"])),
                "counts": counts, "verification": "registration-metadata-only"}

    def repair_info(self, app_id):
        """Read a registration even when its old target is missing or stale."""
        fd = self.open_dir()
        if fd is None:
            raise CompatError("등록된 앱이 없습니다.")
        try:
            record, before = self._snapshot(fd, app_id)
            checks = self._identity_checks(record)
            if self._snapshot(fd, app_id) != (record, before):
                raise CompatError("앱 등록 정보가 변경되었습니다.")
            return {"id": app_id, "name": record["name"], "current": self._repair_fields(record),
                    "checks": checks, "verification": "registration-metadata-only"}
        finally:
            os.close(fd)

    def _repair(self, fd, app_id, engine, target, prefix, sysroot, profile):
        if not isinstance(engine, str) or engine not in ENGINES:
            raise CompatError("등록할 실행 엔진을 명시적으로 선택해 주세요.")
        record, before = self._snapshot(fd, app_id)
        if profile is None and "profile" in record:
            if record["engine"] != engine:
                raise CompatError("엔진 변경 시 기존 실행 설정을 명시적으로 다시 검토해 주세요.")
            profile = record["profile"]
        updated, plan = self._build_record(app_id, record["name"], engine, target, prefix,
                                           sysroot=sysroot, profile=profile)
        changes = {key: record.get(key) != updated.get(key) for key in
                   ("engine", "target", "prefix", "sysroot", "prefix_identity", "sysroot_identity",
                    "profile", "profile_digest")}
        changes["target_identity"] = record["file_identity"] != updated["file_identity"]
        changed = any(changes.values())
        recipe_action = "none"
        if record["engine"] == "wine" and engine == "wine":
            recipe_action = "preserve"
            if "recipe" in record:
                updated.update(version=4 if "profile" in updated else 2,
                               revision=record["revision"], recipe=record["recipe"])
                plan = apply_recipe(plan, WineRecipe.parse(record["recipe"]))
        elif record["engine"] == "wine" and "recipe" in record:
            recipe_action = "drop"
        # A same-engine no-op must not rewrite the registration or invalidate approvals.
        if not changed:
            updated = record
        check_record(updated, app_id)
        validate_plan_identity(plan)
        if self._snapshot(fd, app_id) != (record, before):
            raise CompatError("검토 중 앱 등록 정보가 변경되었습니다.")
        # Include the pinned old registration, the complete newly planned launch,
        # and both records. No caller-supplied argv is ever used.
        import hashlib
        evidence = {"before": before, "old": record, "new": updated,
                    "root": optional_fingerprint(self.root, directory=True), "plan": plan_digest(plan)}
        self._check_root(fd)
        digest = hashlib.sha256(json.dumps(evidence, sort_keys=True, ensure_ascii=True,
                                           separators=(",", ":")).encode("ascii")).hexdigest()
        report = {"id": app_id, "name": record["name"], "current": self._repair_fields(record),
                  "proposed": self._repair_fields(updated), "changes": changes, "changed": changed,
                  "recipe_action": recipe_action, "plan": plan.public(), "digest": digest,
                  "verification": "registration-plan-only"}
        return report, updated, plan, record, before

    def preview_repair(self, app_id, engine, target, prefix=None, *, sysroot=None, profile=None):
        fd = self.open_dir()
        if fd is None:
            raise CompatError("등록된 앱이 없습니다.")
        try:
            return self._repair(fd, app_id, engine, target, prefix, sysroot, profile)[0]
        finally:
            os.close(fd)

    def apply_repair(self, app_id, engine, target, prefix=None, *, sysroot=None, profile=None, digest):
        if os.geteuid() == 0:
            raise CompatError("일반 사용자로 앱 등록을 복구해 주세요.")
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise CompatError("검토한 등록 복구 계획이 필요합니다.")
        name = self.filename(app_id)
        fd = self.open_dir()
        if fd is None:
            raise CompatError("등록된 앱이 없습니다.")
        try:
            self.lock_write(fd)
            report, updated, plan, old, before = self._repair(fd, app_id, engine, target, prefix, sysroot, profile)
            if not hmac.compare_digest(report["digest"], digest):
                raise CompatError("등록 복구 계획이 변경되었습니다. 다시 검토해 주세요.")
            if not report["changed"]:
                return {"id": app_id, "changed": False}
            # Rotate the Wine CAS revision, including when switching into Wine.
            if updated["engine"] == "wine":
                updated = dict(updated, version=4 if "profile" in updated else 2, revision=uuid.uuid4().hex,
                               recipe=updated.get("recipe", WineRecipe().public()))
            check_record(updated, app_id)
            raw = json.dumps(updated, ensure_ascii=False).encode("utf-8")
            if len(raw) > MAX_RECORD:
                raise CompatError("등록 정보가 너무 큽니다.")
            def validate():
                if self._snapshot(fd, app_id) != (old, before):
                    raise CompatError("앱 등록 정보가 변경되었습니다.")
                validate_plan_identity(plan)
            self._replace_record(fd, name, raw, validate=validate)
            return {"id": app_id, "changed": True}
        except OSError as exc:
            raise CompatError("앱 등록 복구를 완료하지 못했습니다. 다시 확인해 주세요.") from exc
        finally:
            os.close(fd)

    def experience(self, app_id):
        try:
            return History(self).view(app_id)
        except (OSError, CompatError):
            return {"runs": [], "status": "unavailable",
                    "verification": "local-invocation-and-user-report-only"}

    def diagnose(self, app_id, *, lookup=None):
        """Read-only registration diagnostics, even when its runtime is missing."""
        import shutil
        from .setup import setup_report, target_setup
        lookup = shutil.which if lookup is None else lookup
        filename = self.filename(app_id)
        fd = self.open_dir()
        if fd is None:
            raise CompatError("등록된 앱이 없습니다.")
        try:
            path = self.root / filename
            record, before = self._snapshot(fd, app_id)
        finally:
            os.close(fd)

        def unchanged():
            for key, identity_key, directory in (("target", "file_identity", False),
                                                  ("prefix", "prefix_identity", True),
                                                  ("sysroot", "sysroot_identity", True)):
                expected = record.get(identity_key)
                if expected is not None and optional_fingerprint(record[key], directory=directory) != tuple(expected):
                    return False
            return optional_fingerprint(path) == before

        if not unchanged():
            raise CompatError("등록한 파일 또는 환경이 변경되었습니다. 확인 후 다시 등록하세요.")
        report = setup_report(lookup=lookup)
        row = next((item for item in report["engines"] if item["engine"] == record["engine"]), None)
        result = {"id": app_id, "name": record["name"], "engine": record["engine"],
                  "preparation": row, "inspection": None, "recommendation": None,
                  "verification": "hints-only"}
        if record["file_identity"] is not None:
            details = target_setup(record["target"], report, lookup=lookup)
            result.update(inspection=details["inspection"], recommendation=details["recommendation"])
        if record["engine"] in SCOPED_ENGINES:
            from .scoped_inventory import diagnose_scope
            result["scoped_inventory"] = diagnose_scope(record["engine"], record["target"], lookup=lookup)
        if record.get("sysroot"):
            from .elf_launch import sysroot_identities
            result["sysroot"] = {"path": record["sysroot"], "status": "loader-unavailable",
                                 "verification": "loader-metadata-only"}
            try:
                _, captured = sysroot_identities(record["target"], record["sysroot"])
                if captured[1][2] == tuple(record["sysroot_identity"]):
                    result["sysroot"]["status"] = "loader-reviewed"
            except CompatError:
                pass
        if record["engine"] == "wine":
            from .components import ComponentManager
            from .prefixes import managed_location
            result["wine_recipe"] = {"id": app_id, "revision": revision_of(record),
                                     "recipe": record.get("recipe", WineRecipe().public())}
            result["components"] = {"status": "manual-only"}
            try:
                manager, name = managed_location(record["prefix"])
                if manager is not None:
                    status = ComponentManager(prefixes=manager).status(name)
                    if status["prefix_path"] == record["prefix"]:
                        result["components"] = dict(status, status="reviewable")
            except (OSError, CompatError, RuntimeError):
                # Component preparation is optional; do not hide other diagnostics.
                pass
        if record["engine"] in ("android", "flatpak", "flatpak-user", "flatpak-system"):
            from .package_readiness import readiness
            result["package_readiness"] = readiness(record["engine"], record["target"], lookup=lookup)
        if record["engine"] == "native-elf" or record.get("sysroot"):
            from .elf_libraries import library_report
            try:
                result["elf_libraries"] = library_report(record["target"], sysroot=record.get("sysroot"))
            except CompatError:
                result["elf_libraries"] = {"status": "unavailable", "verification": "bounded-candidates-only"}
        result["experience"] = self.experience(app_id)
        if not unchanged():
            raise CompatError("진단 중 앱 등록 또는 대상이 변경되었습니다.")
        return result

    def plan(self, app_id):
        self.filename(app_id)
        fd = self.open_dir()
        if fd is None:
            raise CompatError("등록된 앱이 없습니다.")
        try:
            path = self.root / self.filename(app_id)
            record, before = self._snapshot(fd, app_id)
        finally:
            os.close(fd)
        if record["file_identity"] is not None:
            identity = optional_fingerprint(record["target"])
            if identity is None or list(identity) != record["file_identity"]:
                raise CompatError("등록한 파일이 변경되었습니다. 등록 복구에서 검토 후 갱신해 주세요.")
        if record["prefix_identity"] is not None:
            current = optional_fingerprint(record["prefix"], directory=True)
            if current is None or list(current) != record["prefix_identity"]:
                raise CompatError("등록한 Wine prefix가 변경되었습니다. 등록 복구에서 검토 후 갱신해 주세요.")
        if record.get("sysroot"):
            plan = profiled_plan(self.planner, record["engine"], record["target"], record["prefix"],
                                 sysroot=record["sysroot"], profile=record.get("profile"))
            expected = tuple(record["sysroot_identity"])
            if (dict(plan.environment).get("QEMU_LD_PREFIX") != record["sysroot"]
                    or (record["sysroot"], True, expected) not in plan.identities):
                raise CompatError("등록한 게스트 sysroot가 변경되었습니다. 등록 복구에서 검토 후 갱신해 주세요.")
        else:
            plan = profiled_plan(self.planner, record["engine"], record["target"], record["prefix"],
                                 profile=record.get("profile"))
        if plan.operation != "launch":
            raise CompatError("등록한 실행 작업이 변경되었습니다.")
        if record["file_identity"] is not None:
            expected = tuple(record["file_identity"])
            if not any(not directory and fingerprint == expected for _, directory, fingerprint in plan.identities):
                raise CompatError("실행 계획을 만드는 동안 파일이 변경되었습니다.")
        if record["prefix_identity"] is not None:
            expected = tuple(record["prefix_identity"])
            if not any(directory and fp == expected for _, directory, fp in plan.identities):
                raise CompatError("실행 계획을 만드는 동안 Wine prefix가 변경되었습니다.")
        if "profile" in record and profile_record(plan) != (record["profile"], record["profile_digest"]):
            raise CompatError("등록한 실행 설정이 변경되었습니다. 복구에서 검토해 주세요.")
        if "recipe" in record:
            plan = apply_recipe(plan, WineRecipe.parse(record["recipe"]))
        plan = replace(plan, identities=plan.identities + ((str(path), False, before),))
        validate_plan_identity(plan)
        return plan

    def remove(self, app_id):
        name = self.filename(app_id)
        fd = self.open_dir()
        if fd is None:
            raise CompatError("등록된 앱이 없습니다.")
        try:
            self.lock_write(fd)
            approved = self._snapshot(fd, app_id)
            # Remove only this registration's local history under the same
            # lock; an in-flight invocation cannot recreate a removed ID.
            History.clear_locked(fd, app_id)
            # History cleanup can block on fsync. Revalidate before removing
            # the registration name, rather than deleting a replacement.
            if self._snapshot(fd, app_id) != approved:
                raise CompatError("앱 등록 정보가 변경되었습니다. 다시 확인해 주세요.")
            os.unlink(name, dir_fd=fd)
            os.fsync(fd)
            self._check_root(fd)
            try:
                os.stat(name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                raise CompatError("앱 등록 해제 결과를 확인하지 못했습니다.")
        except OSError as exc:
            raise CompatError("앱 등록 해제를 완료하지 못했습니다. 목록을 확인해 주세요.") from exc
        finally:
            os.close(fd)
        return {"id": app_id, "removed": True, "app_data_removed": False}
