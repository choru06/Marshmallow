# SPDX-License-Identifier: MIT
"""Explicit local application registry. No app installation or background scan."""
import json
import os
from pathlib import Path
import re
import stat
import uuid

from .core import CompatError, make_plan, validate_plan_identity
from .identity import optional_fingerprint

ID = re.compile(r"[0-9a-f]{32}")
MAX_RECORD = 32768
MAX_APPS = 4096
FILE_ENGINES = {"wine", "appimage"}
ENGINES = FILE_ENGINES | {"android", "flatpak", "flatpak-user", "flatpak-system", "snap", "steam"}


def default_root():
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    if not base.is_absolute():
        raise CompatError("XDG_DATA_HOME은 절대 경로여야 합니다.")
    return base / "marshmallow-compat-apps"


def name_value(name):
    if not isinstance(name, str) or not 0 < len(name.strip()) <= 120 or any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise CompatError("앱 이름을 확인해 주세요.")
    return name.strip()


def check_record(record, app_id):
    fields = {"version", "id", "name", "engine", "target", "prefix", "file_identity", "prefix_identity"}
    if (not isinstance(record, dict) or set(record) != fields or type(record["version"]) is not int
            or record["version"] != 1 or record["id"] != app_id
            or not isinstance(record["engine"], str) or record["engine"] not in ENGINES
            or not isinstance(record["target"], str) or not 0 < len(record["target"]) <= 4096 or "\0" in record["target"]):
        raise CompatError("저장된 앱 정보 형식이 올바르지 않습니다.")
    name_value(record["name"])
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
            return check_record(json.loads(raw), app_id)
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

    def add(self, name, engine, target, prefix=None):
        name = name_value(name)
        plan = self.planner(engine, target, prefix)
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
        else:
            target, identity = plan.argv[-1], None
        app_id = uuid.uuid4().hex
        record = check_record({"version": 1, "id": app_id, "name": name, "engine": plan.engine,
                               "target": target, "prefix": dict(plan.environment).get("WINEPREFIX"),
                               "file_identity": identity, "prefix_identity": prefix_identity}, app_id)
        raw = json.dumps(record, ensure_ascii=False).encode("utf-8")
        if len(raw) > MAX_RECORD:
            raise CompatError("등록 정보가 너무 큽니다.")
        fd = self.open_dir(create=True)
        temp = ".tmp-" + uuid.uuid4().hex
        created = False
        try:
            if len(self.entries(fd)) >= MAX_APPS:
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

    def plan(self, app_id):
        self.filename(app_id)
        fd = self.open_dir()
        if fd is None:
            raise CompatError("등록된 앱이 없습니다.")
        try:
            record = self.read(fd, app_id)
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
        return plan

    def remove(self, app_id):
        name = self.filename(app_id)
        fd = self.open_dir()
        if fd is None:
            raise CompatError("등록된 앱이 없습니다.")
        try:
            self.read(fd, app_id)
            os.unlink(name, dir_fd=fd)
            os.fsync(fd)
        except OSError as exc:
            raise CompatError("앱 등록 해제를 완료하지 못했습니다. 목록을 확인해 주세요.") from exc
        finally:
            os.close(fd)
        return {"id": app_id, "removed": True, "app_data_removed": False}
