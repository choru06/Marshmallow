# SPDX-License-Identifier: MIT
"""Explicit local application registry. No app installation or background scan."""
from dataclasses import replace
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import uuid

from .core import (CompatError, FILE_ENGINES, SCOPED_ENGINES, QEMU_ELF, make_plan,
                   scoped_target, validate_plan_identity)
from .identity import optional_fingerprint
from .recipes import WineRecipe, apply_recipe
from .experience import History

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


def strict_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise CompatError("저장된 앱 정보에 중복 항목이 있습니다.")
        result[key] = value
    return result


def revision_of(record):
    # The immutable v1 ID serves as the initial compare-and-swap revision.
    return record["id"] if record["version"] == 1 else record["revision"]


def check_record(record, app_id):
    fields = {"version", "id", "name", "engine", "target", "prefix", "file_identity", "prefix_identity"}
    if isinstance(record, dict) and type(record.get("version")) is int and record["version"] == 2:
        fields |= {"revision", "recipe"}
    if isinstance(record, dict) and type(record.get("version")) is int and record["version"] == 3:
        fields |= {"sysroot", "sysroot_identity"}
    if (not isinstance(record, dict) or set(record) != fields or type(record["version"]) is not int
            or record["version"] not in (1, 2, 3) or record["id"] != app_id
            or not isinstance(record["engine"], str) or record["engine"] not in ENGINES
            or not isinstance(record["target"], str) or not 0 < len(record["target"]) <= 4096 or "\0" in record["target"]):
        raise CompatError("저장된 앱 정보 형식이 올바르지 않습니다.")
    name_value(record["name"])
    if record["engine"] in SCOPED_ENGINES:
        scoped_target(record["engine"], record["target"])
    if record["version"] == 2:
        if (record["engine"] != "wine" or not isinstance(record["revision"], str)
                or not ID.fullmatch(record["revision"])):
            raise CompatError("Wine 레시피의 리비전 정보가 올바르지 않습니다.")
        WineRecipe.parse(record["recipe"])
    if record["version"] == 3:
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

    @staticmethod
    def read(fd, app_id):
        try:
            name = Catalog.filename(app_id)
            child = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=fd)
            with os.fdopen(child, "rb") as stream:
                info = os.fstat(stream.fileno())
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                        or info.st_mode & 0o077 or info.st_nlink != 1 or info.st_size > MAX_RECORD):
                    raise CompatError("등록 파일을 안전하게 읽을 수 없습니다.")
                raw = stream.read(MAX_RECORD + 1)
            if len(raw) > MAX_RECORD:
                raise CompatError("등록 파일이 너무 큽니다.")
            return check_record(json.loads(raw, object_pairs_hook=strict_object), app_id)
        except (OSError, UnicodeError, ValueError, RecursionError) as exc:
            if isinstance(exc, CompatError):
                raise
            raise CompatError("등록된 앱을 읽을 수 없습니다.") from exc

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
            # UI listing excludes local file paths and prefix details.
            return {"apps": sorted(apps, key=lambda x: (x["name"].casefold(), x["id"])),
                    "invalid_count": invalid}
        finally:
            os.close(fd)

    def add(self, name, engine, target, prefix=None, *, reuse_existing=False,
            expected_file_identity=None, expected_prefix_identity=None, sysroot=None):
        name = name_value(name)
        plan = (self.planner(engine, target, prefix) if sysroot is None else
                self.planner(engine, target, prefix, sysroot=sysroot))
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
        app_id = uuid.uuid4().hex
        record = {"version": 1, "id": app_id, "name": name, "engine": plan.engine,
                  "target": target, "prefix": dict(plan.environment).get("WINEPREFIX"),
                  "file_identity": identity, "prefix_identity": prefix_identity}
        if sysroot is not None:
            root = dict(plan.environment).get("QEMU_LD_PREFIX")
            root_fp = next((fp for p, directory, fp in plan.identities if directory and p == root), None)
            if plan.engine not in QEMU_ELF or root_fp is None:
                raise CompatError("게스트 sysroot 식별 정보를 확인하지 못했습니다.")
            record.update(version=3, sysroot=root, sysroot_identity=list(root_fp))
        record = check_record(record, app_id)
        raw = json.dumps(record, ensure_ascii=False).encode("utf-8")
        if len(raw) > MAX_RECORD:
            raise CompatError("등록 정보가 너무 큽니다.")
        fd = self.open_dir(create=True)
        temp = ".tmp-" + uuid.uuid4().hex
        created = False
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
                                                              "file_identity", "prefix_identity", "sysroot", "sysroot_identity")):
                        return {"id": existing_id, "name": existing["name"],
                                "engine": existing["engine"], "existing": True}
            if len(ids) >= MAX_APPS:
                raise CompatError("앱 등록 수가 한도에 도달했습니다.")
            child = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                            0o600, dir_fd=fd)
            created = True
            with os.fdopen(child, "wb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            # Atomic publish with no overwrite. Unlink temporary hardlink before
            # directory fsync; a racing reader may conservatively reject it.
            os.link(temp, self.filename(app_id), src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
            os.unlink(temp, dir_fd=fd)
            created = False
            os.fsync(fd)
            return {"id": app_id, "name": name, "engine": plan.engine}
        except OSError as exc:
            raise CompatError("앱 등록을 완료하지 못했습니다. 목록을 다시 확인해 주세요.") from exc
        finally:
            if created:
                try:
                    os.unlink(temp, dir_fd=fd)
                except OSError:
                    pass
            os.close(fd)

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
            record = self.read(fd, app_id)
            if record["engine"] != "wine":
                raise CompatError("Wine 앱만 레시피를 설정할 수 있습니다.")
            return {"id": app_id, "revision": revision_of(record),
                    "recipe": record.get("recipe", WineRecipe().public()),
                    "verification": "configuration-only"}
        finally:
            os.close(fd)

    def configure(self, app_id, expected_revision, recipe):
        name = self.filename(app_id)
        if not isinstance(expected_revision, str) or not ID.fullmatch(expected_revision):
            raise CompatError("현재 앱 레시피 리비전을 확인해 주세요.")
        recipe = WineRecipe.parse(recipe).public()
        fd = self.open_dir()
        if fd is None:
            raise CompatError("등록된 앱이 없습니다.")
        temp = ".tmp-" + uuid.uuid4().hex
        created = False
        try:
            self.lock_write(fd)
            record = self.read(fd, app_id)
            if record["engine"] != "wine":
                raise CompatError("Wine 앱만 레시피를 설정할 수 있습니다.")
            if revision_of(record) != expected_revision:
                raise CompatError("레시피가 변경되었습니다. 다시 조회한 뒤 설정해 주세요.")
            if recipe == record.get("recipe", WineRecipe().public()):
                return {"id": app_id, "revision": expected_revision, "recipe": recipe, "changed": False}
            # Preserve registration target and identity evidence verbatim.
            updated = dict(record, version=2, revision=uuid.uuid4().hex, recipe=recipe)
            check_record(updated, app_id)
            raw = json.dumps(updated, ensure_ascii=False).encode("utf-8")
            if len(raw) > MAX_RECORD:
                raise CompatError("등록 정보가 너무 큽니다.")
            child = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                            0o600, dir_fd=fd)
            created = True
            with os.fdopen(child, "wb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            # Coordinating writers hold the directory lock. External same-uid
            # mutation is not a supported concurrent writer or trust boundary.
            if self.read(fd, app_id) != record:
                raise CompatError("저장된 앱 정보가 바뀌었습니다.")
            os.replace(temp, name, src_dir_fd=fd, dst_dir_fd=fd)
            created = False
            os.fsync(fd)
            return {"id": app_id, "revision": updated["revision"], "recipe": recipe, "changed": True}
        except OSError as exc:
            raise CompatError("레시피 저장을 완료하지 못했습니다. 현재 정보를 다시 확인해 주세요.") from exc
        finally:
            if created:
                try:
                    os.unlink(temp, dir_fd=fd)
                except OSError:
                    pass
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
            before = optional_fingerprint(path)
            record = self.read(fd, app_id)
            if before is None or optional_fingerprint(path) != before:
                raise CompatError("앱 등록 정보가 변경되었습니다.")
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
            before = optional_fingerprint(path)
            record = self.read(fd, app_id)
            after = optional_fingerprint(path)
            if before is None or after != before:
                raise CompatError("앱 등록 정보가 바뀌었습니다. 다시 실행 계획을 만들어 주세요.")
        finally:
            os.close(fd)
        if record["file_identity"] is not None:
            identity = optional_fingerprint(record["target"])
            if identity is None or list(identity) != record["file_identity"]:
                raise CompatError("등록한 파일이 변경되었습니다. 확인 후 새로 등록해 주세요.")
        if record["prefix_identity"] is not None:
            current = optional_fingerprint(record["prefix"], directory=True)
            if current is None or list(current) != record["prefix_identity"]:
                raise CompatError("등록한 Wine prefix가 변경되었습니다. 확인 후 새로 등록해 주세요.")
        if record.get("sysroot"):
            plan = self.planner(record["engine"], record["target"], record["prefix"], sysroot=record["sysroot"])
            expected = tuple(record["sysroot_identity"])
            if (dict(plan.environment).get("QEMU_LD_PREFIX") != record["sysroot"]
                    or (record["sysroot"], True, expected) not in plan.identities):
                raise CompatError("등록한 게스트 sysroot가 변경되었습니다. 다시 등록해 주세요.")
        else:
            plan = self.planner(record["engine"], record["target"], record["prefix"])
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
        if record["version"] == 2:
            plan = apply_recipe(plan, WineRecipe.parse(record["recipe"]))
        return replace(plan, identities=plan.identities + ((str(path), False, before),))

    def remove(self, app_id):
        name = self.filename(app_id)
        fd = self.open_dir()
        if fd is None:
            raise CompatError("등록된 앱이 없습니다.")
        try:
            self.lock_write(fd)
            self.read(fd, app_id)
            # Remove only this registration's local history under the same
            # lock; an in-flight invocation cannot recreate a removed ID.
            History.clear_locked(fd, app_id)
            os.unlink(name, dir_fd=fd)
            os.fsync(fd)
        except OSError as exc:
            raise CompatError("앱 등록 해제를 완료하지 못했습니다. 목록을 확인해 주세요.") from exc
        finally:
            os.close(fd)
        return {"id": app_id, "removed": True, "app_data_removed": False}
