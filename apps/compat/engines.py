# SPDX-License-Identifier: MIT
"""Explicitly selected installed Wine bundles; no download or auto-upgrade."""
from dataclasses import dataclass, replace
import json
import os
from pathlib import Path
import stat
import uuid

from .core import CompatError
from .identity import file_stamp, optional_fingerprint

COMMANDS = ("wine", "wineboot", "wineserver")
MAX_RECORD = 16384
MARKER = ".mallow-engine-required"


def capture_bundle(value):
    if (not isinstance(value, str) or not value or len(value) > 4096
            or "\0" in value or ":" in value or not os.path.isabs(value)):
        raise CompatError("Wine bin 폴더의 절대 경로를 지정해 주세요.")
    try:
        folder = Path(value).resolve(strict=True)
        if ":" in str(folder):
            raise CompatError("Wine bin 폴더 경로에 콜론을 사용할 수 없습니다.")
        info = folder.stat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0, os.getuid())
                or info.st_mode & 0o022):
            raise CompatError("공유 쓰기가 불가능한 Wine bin 폴더를 선택해 주세요.")
        # Keep evidence from the exact metadata used for the safety checks.
        directory_stamp = (str(folder), info.st_dev, info.st_ino, info.st_uid, info.st_mode)
        result = [(str(folder), True, directory_stamp)]
        for name in COMMANDS:
            path = folder / name
            actual = path.resolve(strict=True)
            # Preserve the invocation name (some Wine entrypoints are links).
            # A link out of this bin directory is deliberately unsupported.
            if actual.parent != folder:
                raise CompatError("Wine 엔진의 실행 파일은 같은 bin 폴더 안에 있어야 합니다.")
            info = actual.stat()
            if (not stat.S_ISREG(info.st_mode) or info.st_uid not in (0, os.getuid())
                    or info.st_mode & 0o6022 or not os.access(actual, os.X_OK)):
                raise CompatError("Wine 엔진 실행 파일의 소유권과 실행 권한을 확인해 주세요.")
            evidence = (str(actual), *file_stamp(info))
            if optional_fingerprint(path) != evidence:
                raise CompatError("Wine 엔진 검사 중 실행 파일이 변경되었습니다.")
            result.append((str(path), False, evidence))
        # Checking a later command can race with replacement of an earlier
        # command or the entire folder. Never return mixed-generation evidence.
        if any(optional_fingerprint(p, directory) != fp for p, directory, fp in result):
            raise CompatError("Wine 엔진 검사 중 실행 파일 또는 폴더가 변경되었습니다.")
        return str(folder), tuple(result)
    except (OSError, RuntimeError) as exc:
        raise CompatError("wine, wineboot, wineserver가 있는 bin 폴더를 선택해 주세요.") from exc


def record_name(name):
    return ".engine-" + name + ".json"


def strict_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise CompatError("Wine 엔진 정보에 중복 항목이 있습니다.")
        result[key] = value
    return result


@dataclass(frozen=True)
class EngineBinding:
    folder: str
    identities: tuple

    def binary(self, name):
        if name not in COMMANDS:
            raise CompatError("지원하지 않는 Wine 엔진 명령입니다.")
        return str(Path(self.folder) / name)

    def decorate(self, plan):
        env = dict(plan.environment)
        env.update(WINELOADER=self.binary("wine"), WINESERVER=self.binary("wineserver"))
        return replace(plan, environment=tuple(env.items()),
                       identities=plan.identities + self.identities,
                       wine_engine_dir=self.folder)

    def public(self):
        return {"engine": "explicit-bundle", "bin_dir": self.folder,
                "verification": "entrypoint-identities-only", "version": None}


def marker_present(prefix_fd):
    try:
        info = os.stat(MARKER, dir_fd=prefix_fd, follow_symlinks=False)
    except FileNotFoundError:
        return False
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1 or info.st_size != 0):
        raise CompatError("Wine 엔진 필수 연결 표시가 손상되었습니다.")
    return True


def read_binding(root_fd, root, name, prefix_path, prefix_fd):
    required = marker_present(prefix_fd)
    filename = record_name(name)
    path = Path(root) / filename
    try:
        child = os.open(filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                        dir_fd=root_fd)
    except FileNotFoundError:
        if required:
            raise CompatError("Wine 엔진 연결 정보가 없습니다. 시스템 엔진으로 전환하지 않습니다.")
        return None
    except OSError as exc:
        raise CompatError("Wine 엔진 연결 정보를 열 수 없습니다.") from exc
    try:
        with os.fdopen(child, "rb") as stream:
            if not required:
                raise CompatError("Wine 엔진 필수 연결 표시가 없습니다.")
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1
                    or info.st_size > MAX_RECORD):
                raise CompatError("Wine 엔진 연결 정보의 권한 또는 형식이 올바르지 않습니다.")
            raw = stream.read(MAX_RECORD + 1)
            after = os.fstat(stream.fileno())
        before_tuple = (info.st_dev, info.st_ino, info.st_uid, info.st_mode,
                        info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        after_tuple = (after.st_dev, after.st_ino, after.st_uid, after.st_mode,
                       after.st_size, after.st_mtime_ns, after.st_ctime_ns)
        record_fp = optional_fingerprint(path)
        if (len(raw) > MAX_RECORD or before_tuple != after_tuple or record_fp is None
                or record_fp[1:] != before_tuple or path.is_symlink()):
            raise CompatError("Wine 엔진 연결 정보가 변경되었습니다.")
        record = json.loads(raw, object_pairs_hook=strict_object)
        if (not isinstance(record, dict) or set(record) != {"version", "prefix", "bundle", "identities"}
                or type(record["version"]) is not int or record["version"] != 1):
            raise CompatError("Wine 엔진 연결 정보의 형식이 올바르지 않습니다.")
        prefix_fp = optional_fingerprint(prefix_path, True)
        if prefix_fp is None or record["prefix"] != list(prefix_fp):
            raise CompatError("연결한 Wine 환경이 변경되었습니다. 새 환경을 만들어 주세요.")
        folder, entries = capture_bundle(record["bundle"])
        expected = [[p, d, list(fp)] for p, d, fp in entries]
        if folder != record["bundle"] or record["identities"] != expected:
            raise CompatError("연결한 Wine 엔진이 변경되었습니다. 자동 교체하지 않습니다.")
        return EngineBinding(folder, entries + ((str(path), False, record_fp),))
    except (OSError, UnicodeError, ValueError, RecursionError) as exc:
        if isinstance(exc, CompatError):
            raise
        raise CompatError("Wine 엔진 연결 정보를 읽을 수 없습니다.") from exc


def publish_binding(root_fd, root, name, prefix_path, prefix_fd, bin_dir, *, expected_plan=None):
    if marker_present(prefix_fd) or read_binding(root_fd, root, name, prefix_path, prefix_fd) is not None:
        raise CompatError("Wine 엔진이 이미 연결되었거나 연결 정보가 손상되었습니다.")
    folder, entries = capture_bundle(bin_dir)
    prefix_fp = optional_fingerprint(prefix_path, True)
    if prefix_fp is None:
        raise CompatError("Wine 환경 식별 정보를 확인하지 못했습니다.")
    if expected_plan is not None and (prefix_path, prefix_fp, folder, entries) != expected_plan:
        raise CompatError("Wine 엔진 연결 계획이 변경되었습니다. 다시 확인해 주세요.")
    record = {"version": 1, "prefix": list(prefix_fp), "bundle": folder,
              "identities": [[p, d, list(fp)] for p, d, fp in entries]}
    raw = json.dumps(record, ensure_ascii=False).encode("utf-8")
    if len(raw) > MAX_RECORD:
        raise CompatError("Wine 엔진 연결 정보가 너무 큽니다.")
    temp = ".tmp-engine-" + uuid.uuid4().hex
    created = False
    child = None
    path = Path(root) / record_name(name)

    def stamp(info):
        return (str(path), info.st_dev, info.st_ino, info.st_uid, info.st_mode,
                info.st_size, info.st_mtime_ns, info.st_ctime_ns)

    try:
        # Publish the fail-closed marker first. An interrupted binding
        # deliberately leaves an unusable empty prefix rather than fallback.
        marker = os.open(MARKER, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                         0o600, dir_fd=prefix_fd)
        try:
            os.fsync(marker)
        finally:
            os.close(marker)
        os.fsync(prefix_fd)
        child = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                        0o600, dir_fd=root_fd)
        created = True
        with os.fdopen(child, "wb", closefd=False) as stream:
            stream.write(raw)
            stream.flush()
            written = stamp(os.fstat(child))
            os.fsync(stream.fileno())
        if (stamp(os.fstat(child)) != written
                or stamp(os.stat(temp, dir_fd=root_fd, follow_symlinks=False)) != written):
            raise CompatError("Wine 엔진 임시 정보가 변경되었습니다.")
        os.link(f"/proc/self/fd/{child}", record_name(name), dst_dir_fd=root_fd, follow_symlinks=True)
        cleanup_error = None
        try:
            if not os.path.samestat(os.stat(temp, dir_fd=root_fd, follow_symlinks=False), os.fstat(child)):
                raise CompatError("Wine 엔진 임시 정보가 변경되었습니다.")
            os.unlink(temp, dir_fd=root_fd)
        except (OSError, CompatError) as exc:
            cleanup_error = exc
        created = False
        linked = stamp(os.fstat(child))
        os.fsync(root_fd)
        if (cleanup_error is not None or linked[:-1] != written[:-1]
                or stamp(os.fstat(child)) != linked or os.fstat(child).st_nlink != 1
                or stamp(os.stat(record_name(name), dir_fd=root_fd, follow_symlinks=False)) != linked
                or optional_fingerprint(path) != linked):
            raise CompatError("Wine 엔진 연결 정보가 공개 중 변경되었습니다.")
        binding = read_binding(root_fd, root, name, prefix_path, prefix_fd)
        if (binding is None or binding.folder != folder
                or binding.identities != entries + ((str(path), False, linked),)):
            raise CompatError("Wine 엔진 연결 정보를 다시 확인해 주세요.")
        return binding
    except FileExistsError as exc:
        raise CompatError("Wine 엔진이 이미 연결되어 있습니다. 기존 설정을 유지합니다.") from exc
    except OSError as exc:
        raise CompatError("Wine 엔진 연결 저장에 실패했습니다. 상태를 다시 확인해 주세요.") from exc
    finally:
        if created:
            try:
                if os.path.samestat(os.stat(temp, dir_fd=root_fd, follow_symlinks=False), os.fstat(child)):
                    os.unlink(temp, dir_fd=root_fd)
            except OSError:
                pass
        if child is not None:
            os.close(child)
