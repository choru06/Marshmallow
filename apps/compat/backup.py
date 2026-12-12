# SPDX-License-Identifier: MIT
"""Explicit offline Wine prefix backup/restore, directory bundles, no extraction."""
import argparse
from contextlib import contextmanager
import ctypes
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import uuid

from .core import CompatError
from .prefixes import PrefixManager, private_directory, prefix_state, valid_name

DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
READ = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
WRITE = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
MAX_ENTRIES = 50000
MAX_DEPTH = 32
MAX_MANIFEST = 16 * 1024 * 1024
MAX_FILE = 16 * 1024**3
MAX_TOTAL = 64 * 1024**3
CHUNK = 256 * 1024
MARKER = ".mallow-engine-required"
SHA = re.compile(r"[0-9a-f]{64}")


def stamp(info):
    return (info.st_dev, info.st_ino, info.st_uid, info.st_mode, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def component(value):
    if (not isinstance(value, str) or not value or value in (".", "..")
            or "/" in value or "\0" in value):
        raise CompatError("백업 경로 구성 요소가 올바르지 않습니다.")
    try:
        if len(os.fsencode(value)) > 255:
            raise CompatError("백업 경로 구성 요소가 너무 깁니다.")
    except UnicodeError as exc:
        raise CompatError("백업 경로 인코딩을 확인해 주세요.") from exc
    return value


def path_key(value):
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_DEPTH:
        raise CompatError("백업 경로 깊이를 확인해 주세요.")
    key = tuple(component(x) for x in value)
    if len(os.fsencode("/".join(key))) > 4095 or key[0] == MARKER:
        raise CompatError("지원하지 않는 백업 경로입니다.")
    return key


def link_target(value):
    if not isinstance(value, str) or not value or "\0" in value:
        raise CompatError("백업 링크 대상이 올바르지 않습니다.")
    try:
        if len(os.fsencode(value)) > 4095:
            raise CompatError("백업 링크 대상이 너무 깁니다.")
    except UnicodeError as exc:
        raise CompatError("백업 링크 인코딩을 확인해 주세요.") from exc
    return value


def lock(fd, exclusive=True):
    try:
        fcntl.flock(fd, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        raise CompatError("다른 관리 작업이 진행 중입니다.") from exc


def absent(fd, name):
    try:
        os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return True
    return False


def reject_binding(root_fd, fd, name):
    # Compatible with the independent explicit-engine binding PR. Never
    # clone or silently discard its metadata or an interrupted binding.
    if not absent(root_fd, ".engine-" + name + ".json") or not absent(fd, MARKER):
        raise CompatError("엔진이 명시적으로 연결된 환경은 아직 백업/복원하지 않습니다.")


def ensure_general_user():
    if os.geteuid() == 0:
        raise CompatError("관리자(root) 계정에서는 Wine 환경을 백업/복원하지 않습니다.")


def stage_matches(root_fd, name, fd):
    try:
        current = os.stat(name, dir_fd=root_fd, follow_symlinks=False)
    except FileNotFoundError:
        return False
    return os.path.samestat(os.fstat(fd), current)


def publish(root_fd, temporary, final, fd):
    """Linux atomic no-replace publication of the checked staging directory."""
    try:
        rename = ctypes.CDLL(None, use_errno=True).renameat2
    except AttributeError as exc:
        raise CompatError("원자적 덮어쓰기 금지 이동을 지원하지 않는 시스템입니다.") from exc
    rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    source_name, target_name = os.fsencode(temporary), os.fsencode(final)
    # Complete potentially blocking preparation before the final observations.
    private_directory(fd)
    if not stage_matches(root_fd, temporary, fd):
        raise CompatError("공개할 임시 작업 폴더가 변경되었습니다.")
    if rename(root_fd, source_name, root_fd, target_name, 1):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))
    os.fsync(root_fd)
    # renameat2 protects the destination from overwrite, not the source
    # name from replacement. Verify the receipt before reporting success.
    if not stage_matches(root_fd, final, fd):
        raise CompatError("공개된 폴더가 변경되었습니다. 직접 확인해 주세요.")


def cleanup_stage(root_fd, name, fd):
    # Work below the pinned directory, never recursively remove the root
    # name: it could refer to another directory after an identity check.
    if not stage_matches(root_fd, name, fd):
        return
    listing = os.open(".", DIR, dir_fd=fd)
    try:
        with os.scandir(listing) as entries:
            for entry in entries:
                if not stage_matches(root_fd, name, fd):
                    return
                if entry.is_dir(follow_symlinks=False):
                    shutil.rmtree(entry.name, dir_fd=fd)
                else:
                    os.unlink(entry.name, dir_fd=fd)
    finally:
        os.close(listing)
    if stage_matches(root_fd, name, fd):
        os.rmdir(name, dir_fd=root_fd)


@contextmanager
def staging(root_fd, final):
    if not absent(root_fd, final):
        raise CompatError("같은 이름이 이미 있습니다. 기존 데이터를 보존했습니다.")
    name = ".backup-stage-" + uuid.uuid4().hex
    os.mkdir(name, mode=0o700, dir_fd=root_fd)
    fd = None
    owned = False
    try:
        # Observe the newly created name before opening it. Do not adopt a
        # substituted private directory, even if it is empty and user-owned.
        created = os.stat(name, dir_fd=root_fd, follow_symlinks=False)
        fd = os.open(name, DIR, dir_fd=root_fd)
        opened = private_directory(fd)
        if not os.path.samestat(created, opened):
            raise CompatError("임시 작업 폴더가 변경되었습니다.")
        # mkdir does not return an inode: also reject pre-observation
        # substitution carrying unrelated data before taking cleanup ownership.
        with os.scandir(fd) as entries:
            if next(entries, None) is not None:
                raise CompatError("임시 작업 폴더가 비어 있지 않습니다.")
        if not stage_matches(root_fd, name, fd):
            raise CompatError("임시 작업 폴더가 변경되었습니다.")
        owned = True
        yield name, fd
    finally:
        if fd is not None:
            try:
                # If the name was moved, replaced or published, leave it
                # untouched. An unverified stage is safer left for recovery.
                if owned:
                    cleanup_stage(root_fd, name, fd)
            except OSError as exc:
                raise CompatError("임시 작업 폴더 정리에 실패했습니다. 숨김 staging 폴더를 확인해 주세요.") from exc
            finally:
                os.close(fd)


def write_all(fd, data):
    view = memoryview(data)
    while view:
        count = os.write(fd, view)
        if count <= 0:
            raise OSError("short write")
        view = view[count:]


def transfer(src, expected, dst=None):
    if expected < 0 or expected > MAX_FILE:
        raise CompatError("파일 크기 한도를 초과했습니다.")
    digest = hashlib.sha256()
    remaining = expected
    zeroes = bytes(CHUNK) if dst is not None else None
    trailing_hole = False
    while remaining:
        data = os.read(src, min(CHUNK, remaining))
        if not data:
            raise CompatError("파일 크기가 변경되었습니다.")
        digest.update(data)
        if dst is not None:
            trailing_hole = data == zeroes[:len(data)]
            if trailing_hole:
                os.lseek(dst, len(data), os.SEEK_CUR)
            else:
                write_all(dst, data)
        remaining -= len(data)
    if os.read(src, 1):
        raise CompatError("파일 크기가 변경되었습니다.")
    if trailing_hole:
        os.ftruncate(dst, expected)
    return digest.hexdigest()


def object_name(index):
    return f"{index:08d}.bin"


def scan_tree(root_fd, objects_fd=None, *, expected=None):
    """Bounded descriptor walk. Copy regular bytes only; links are metadata."""
    # Verification compares each observation against the first scan instead
    # of retaining a second manifest and identity map.
    if expected is not None and objects_fd is not None:
        raise ValueError("verification cannot copy objects")
    remaining = set(expected) if expected is not None else None
    records, identities = [], {}
    device = os.fstat(root_fd).st_dev
    total = count = 0

    def remember(key, info):
        identity = stamp(info)
        if expected is None:
            identities[key] = identity
        else:
            if expected.get(key) != identity:
                raise CompatError("백업 중 원본 환경이 변경되었습니다.")
            remaining.discard(key)

    def walk(fd, parents):
        nonlocal total, count
        before = os.fstat(fd)
        remember(parents, before)
        # Bound before allocating a sorted list.
        names = []
        with os.scandir(fd) as it:
            for entry in it:
                if count + len(names) >= MAX_ENTRIES:
                    raise CompatError("백업 항목 수 한도를 초과했습니다.")
                names.append(entry.name)
        for name in sorted(names):
            key = path_key(list(parents + (name,)))
            if count >= MAX_ENTRIES:
                raise CompatError("백업 항목 수 한도를 초과했습니다.")
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if info.st_uid != os.getuid() or info.st_dev != device:
                raise CompatError("다른 소유자 또는 다른 파일시스템 항목은 지원하지 않습니다.")
            remember(key, info)
            index = count
            count += 1
            item = {"path": list(key)} if expected is None else None
            if stat.S_ISDIR(info.st_mode):
                if item is not None:
                    item["type"] = "directory"
                    records.append(item)
                child = os.open(name, DIR, dir_fd=fd)
                try:
                    if stamp(os.fstat(child)) != stamp(info):
                        raise CompatError("백업 중 폴더가 바뀌었습니다.")
                    walk(child, key)
                    if stamp(os.fstat(child)) != stamp(info):
                        raise CompatError("백업 중 폴더가 바뀌었습니다.")
                finally:
                    os.close(child)
            elif stat.S_ISLNK(info.st_mode):
                target = link_target(os.readlink(name, dir_fd=fd))
                if item is not None:
                    item.update(type="link", target=target)
                    records.append(item)
            elif stat.S_ISREG(info.st_mode):
                if info.st_nlink != 1:
                    raise CompatError("하드링크 파일은 현재 백업 형식에서 지원하지 않습니다.")
                if info.st_size > MAX_FILE or total + info.st_size > MAX_TOTAL:
                    raise CompatError("백업 데이터 크기 한도를 초과했습니다.")
                total += info.st_size
                if item is not None:
                    item.update(type="file", size=info.st_size, executable=bool(info.st_mode & stat.S_IXUSR))
                if objects_fd is not None:
                    source = os.open(name, READ, dir_fd=fd)
                    destination = None
                    try:
                        if stamp(os.fstat(source)) != stamp(info):
                            raise CompatError("백업 중 파일이 변경되었습니다.")
                        destination = os.open(object_name(index), WRITE, 0o600, dir_fd=objects_fd)
                        item["sha256"] = transfer(source, info.st_size, destination)
                        os.fsync(destination)
                        if stamp(os.fstat(source)) != stamp(info):
                            raise CompatError("백업 중 파일이 변경되었습니다.")
                    finally:
                        os.close(source)
                        if destination is not None:
                            os.close(destination)
                if item is not None:
                    records.append(item)
            else:
                raise CompatError("소켓, FIFO, 장치 등 특수 파일은 백업하지 않습니다.")
            if stamp(os.stat(name, dir_fd=fd, follow_symlinks=False)) != stamp(info):
                raise CompatError("백업 중 원본 항목이 변경되었습니다.")
        if stamp(os.fstat(fd)) != stamp(before):
            raise CompatError("백업 중 폴더가 변경되었습니다.")

    walk(root_fd, ())
    # Reuse first-scan keys; reject a missing path even if a filesystem
    # enumeration returned a duplicate name.
    if remaining:
        raise CompatError("백업 중 원본 환경이 변경되었습니다.")
    return records, identities, total


def strict_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise CompatError("백업 manifest에 중복 항목이 있습니다.")
        result[key] = value
    return result


def validate_manifest(manifest):
    if (not isinstance(manifest, dict) or set(manifest) != {"version", "entries", "total_bytes"}
            or type(manifest["version"]) is not int or manifest["version"] != 1
            or not isinstance(manifest["entries"], list) or len(manifest["entries"]) > MAX_ENTRIES
            or type(manifest["total_bytes"]) is not int):
        raise CompatError("백업 manifest 형식이 올바르지 않습니다.")
    paths, total = {}, 0
    for item in manifest["entries"]:
        if not isinstance(item, dict) or "path" not in item or "type" not in item:
            raise CompatError("백업 항목 형식이 올바르지 않습니다.")
        key = path_key(item["path"])
        kind = item["type"]
        if key in paths or (key[:-1] and paths.get(key[:-1]) != "directory"):
            raise CompatError("백업 경로가 중복되거나 상위 폴더가 올바르지 않습니다.")
        if kind == "directory" and set(item) == {"path", "type"}:
            pass
        elif kind == "link" and set(item) == {"path", "type", "target"}:
            link_target(item["target"])
        elif (kind == "file" and set(item) == {"path", "type", "size", "executable", "sha256"}
              and type(item["size"]) is int and 0 <= item["size"] <= MAX_FILE
              and type(item["executable"]) is bool and isinstance(item["sha256"], str)
              and SHA.fullmatch(item["sha256"])):
            total += item["size"]
            if total > MAX_TOTAL:
                raise CompatError("백업 총 크기 한도를 초과했습니다.")
        else:
            raise CompatError("백업 항목 형식이 올바르지 않습니다.")
        paths[key] = kind
    if total != manifest["total_bytes"] or paths.get(("drive_c",)) != "directory" or any(
            paths.get((name,)) != "file" for name in ("system.reg", "user.reg")):
        raise CompatError("Wine 백업 구조 또는 데이터 크기가 올바르지 않습니다.")
    return manifest


def read_manifest(fd):
    child = os.open("manifest.json", READ, dir_fd=fd)
    with os.fdopen(child, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1
                or info.st_size > MAX_MANIFEST):
            raise CompatError("백업 manifest 권한 또는 크기를 확인해 주세요.")
        raw = stream.read(MAX_MANIFEST + 1)
        if (len(raw) > MAX_MANIFEST or stamp(os.fstat(stream.fileno())) != stamp(info)
                or stamp(os.stat("manifest.json", dir_fd=fd, follow_symlinks=False)) != stamp(info)):
            raise CompatError("백업 manifest가 변경되었습니다.")
    try:
        return validate_manifest(json.loads(raw, object_pairs_hook=strict_object))
    except (ValueError, UnicodeError, RecursionError) as exc:
        if isinstance(exc, CompatError):
            raise
        raise CompatError("백업 manifest를 해석할 수 없습니다.") from exc


@contextmanager
def parent_view(root_fd, key):
    fd = os.dup(root_fd)
    try:
        for part in key[:-1]:
            child = os.open(part, DIR, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd, key[-1]
    finally:
        os.close(fd)


def check_objects(objects_fd, manifest, target_fd=None):
    expected = {object_name(i) for i, item in enumerate(manifest["entries"]) if item["type"] == "file"}
    with os.scandir(objects_fd) as entries:
        for index, entry in enumerate(entries):
            if index >= MAX_ENTRIES or entry.name not in expected:
                raise CompatError("백업 객체 목록이 manifest와 다릅니다.")
            expected.remove(entry.name)
    if expected:
        raise CompatError("백업 객체가 누락되었습니다.")
    for index, item in enumerate(manifest["entries"]):
        key = tuple(item["path"])
        kind = item["type"]
        if kind == "directory" and target_fd is not None:
            with parent_view(target_fd, key) as (parent, name):
                os.mkdir(name, mode=0o700, dir_fd=parent)
        if kind != "file":
            continue
        filename = object_name(index)
        source = os.open(filename, READ, dir_fd=objects_fd)
        try:
            info = os.fstat(source)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1 or info.st_size != item["size"]):
                raise CompatError("백업 객체 형식/권한/크기가 일치하지 않습니다.")
            if target_fd is None:
                digest = transfer(source, item["size"])
            else:
                with parent_view(target_fd, key) as (parent, name):
                    dest = os.open(name, WRITE, 0o700 if item["executable"] else 0o600, dir_fd=parent)
                    try:
                        digest = transfer(source, item["size"], dest)
                        os.fsync(dest)
                    finally:
                        os.close(dest)
            if (digest != item["sha256"] or stamp(os.fstat(source)) != stamp(info)
                    or stamp(os.stat(filename, dir_fd=objects_fd, follow_symlinks=False)) != stamp(info)):
                raise CompatError("백업 객체의 SHA-256 또는 식별 정보가 일치하지 않습니다.")
        finally:
            os.close(source)


def sync_restore_directories(target_fd, manifest):
    # The validated manifest lists parents before children. Sync each private
    # directory once, bottom-up, after all files and links are complete.
    for item in reversed(manifest["entries"]):
        if item["type"] == "directory":
            with parent_view(target_fd, tuple(item["path"])) as (parent, name):
                child = os.open(name, DIR, dir_fd=parent)
                try:
                    os.fsync(child)
                finally:
                    os.close(child)


def external_link(key, target):
    # Conservative lexical classification. Even a lexical internal link can
    # resolve through another link, so restore requires explicit approval
    # for ALL symlinks, not merely links flagged as external.
    if target.startswith("/"):
        return True
    depth = len(key) - 1
    for part in target.split("/"):
        if part == "..":
            depth -= 1
            if depth < 0:
                return True
        elif part not in ("", "."):
            depth += 1
    return False


def summary(name, manifest):
    links = [item for item in manifest["entries"] if item["type"] == "link"]
    return {"backup": name, "entries": len(manifest["entries"]), "total_bytes": manifest["total_bytes"],
            "links": len(links), "external_link_hints": sum(external_link(x["path"], x["target"]) for x in links)}


class BackupManager:
    def __init__(self, prefixes=None, backup_root=None):
        self.prefixes = prefixes or PrefixManager()
        root = Path(backup_root) if backup_root is not None else self.prefixes.root.with_name("marshmallow-compat-backups")
        self.backups = PrefixManager(root)
        a, b = self.prefixes.root.resolve(strict=False), root.resolve(strict=False)
        if a == b or a in b.parents or b in a.parents:
            raise CompatError("백업 저장소와 Wine 환경 저장소는 분리되어야 합니다.")

    @contextmanager
    def open_backup(self, name):
        with self.backups.open_root() as root_fd:
            if root_fd is None:
                raise CompatError("백업 저장소가 없습니다.")
            with self.backups.open_prefix(root_fd, name) as fd:
                lock(fd, exclusive=False)
                self.backups.checked_path(root_fd, fd, name)
                before = stamp(os.fstat(fd))
                manifest_before = stamp(os.stat("manifest.json", dir_fd=fd, follow_symlinks=False))
                manifest = read_manifest(fd)
                objects = os.open("objects", DIR, dir_fd=fd)
                try:
                    private_directory(objects)
                    objects_before = stamp(os.fstat(objects))
                    yield manifest, objects
                    if (stamp(os.fstat(fd)) != before or stamp(os.fstat(objects)) != objects_before
                            or stamp(os.stat("manifest.json", dir_fd=fd, follow_symlinks=False)) != manifest_before
                            or stamp(os.stat("objects", dir_fd=fd, follow_symlinks=False)) != objects_before):
                        raise CompatError("검증 중 백업 저장소가 변경되었습니다.")
                    self.backups.checked_path(root_fd, fd, name)
                finally:
                    os.close(objects)

    def create(self, prefix, name, *, offline=False):
        ensure_general_user()
        valid_name(prefix)
        valid_name(name)
        if offline is not True:
            raise CompatError("모든 Wine 앱과 관련 프로세스를 종료하고 --confirm-offline으로 확인해 주세요.")
        with self.prefixes.open_root() as root_fd:
            if root_fd is None:
                raise CompatError("Wine 관리 환경이 없습니다.")
            with self.prefixes.open_prefix(root_fd, prefix) as source:
                lock(source)
                reject_binding(root_fd, source, prefix)
                if prefix_state(source) != "layout-present":
                    raise CompatError("초기화 구조가 확인된 환경만 백업할 수 있습니다.")
                original_path = self.prefixes.checked_path(root_fd, source, prefix)
                with self.backups.open_root(create=True) as dest_root:
                    if len(self.backups.names(dest_root)) >= 4096:
                        raise CompatError("백업 수가 한도에 도달했습니다.")
                    with staging(dest_root, name) as (temporary, dest):
                        os.mkdir("objects", mode=0o700, dir_fd=dest)
                        objects = os.open("objects", DIR, dir_fd=dest)
                        try:
                            entries, identities, total = scan_tree(source, objects)
                            _, _, current_total = scan_tree(source, expected=identities)
                            if total != current_total:
                                raise CompatError("백업 중 원본 환경이 변경되었습니다.")
                            reject_binding(root_fd, source, prefix)
                            if self.prefixes.checked_path(root_fd, source, prefix) != original_path:
                                raise CompatError("백업 중 원본 경로가 변경되었습니다.")
                            manifest = validate_manifest({"version": 1, "entries": entries, "total_bytes": total})
                            raw = json.dumps(manifest, ensure_ascii=True, separators=(",", ":")).encode("ascii")
                            if len(raw) > MAX_MANIFEST:
                                raise CompatError("백업 manifest 크기 한도를 초과했습니다.")
                            os.fsync(objects)
                            child = os.open("manifest.json", WRITE, 0o600, dir_fd=dest)
                            try:
                                write_all(child, raw)
                                os.fsync(child)
                            finally:
                                os.close(child)
                            os.fsync(dest)
                            publish(dest_root, temporary, name, dest)
                        finally:
                            os.close(objects)
        return {**summary(name, manifest), "verification": "offline-attested-stable-read",
                "atomic_source_snapshot": False, "source_modified": False}

    def inspect(self, name):
        """Read metadata only so users can review every link before restore."""
        valid_name(name)
        with self.open_backup(name) as (manifest, _):
            links = [{"path": item["path"], "target": item["target"],
                      "external_hint": external_link(item["path"], item["target"])}
                     for item in manifest["entries"] if item["type"] == "link"]
        return {**summary(name, manifest), "link_records": links,
                "verification": "metadata-only", "content_hashes_verified": False}

    def verify(self, name):
        valid_name(name)
        with self.open_backup(name) as (manifest, objects):
            check_objects(objects, manifest)
        return {**summary(name, manifest), "verification": "manifest-and-content-hashes",
                "trusted": False, "runtime_verified": False}

    def restore(self, name, prefix, *, allow_links=False):
        ensure_general_user()
        valid_name(name)
        valid_name(prefix)
        # Keep the destination staging private until the source backup context
        # has completed its final identity checks.
        with self.prefixes.open_root(create=True) as root_fd:
            if not absent(root_fd, ".engine-" + prefix + ".json"):
                raise CompatError("복원 이름에 기존 엔진 연결 정보가 있습니다.")
            if len(self.prefixes.names(root_fd)) >= 4096:
                raise CompatError("Wine 환경 수가 한도에 도달했습니다.")
            with staging(root_fd, prefix) as (temporary, dest):
                with self.open_backup(name) as (manifest, objects):
                    # A backup is data, not a trusted execution recipe.
                    if any(x["type"] == "link" for x in manifest["entries"]) and allow_links is not True:
                        raise CompatError("백업의 링크 정보를 확인하고 --allow-links로 명시적으로 승인해 주세요.")
                    check_objects(objects, manifest, dest)
                    # Links are created last, after all file writes, never followed.
                    for item in manifest["entries"]:
                        if item["type"] == "link":
                            with parent_view(dest, tuple(item["path"])) as (parent, entry):
                                os.symlink(item["target"], entry, dir_fd=parent)
                    if prefix_state(dest) != "layout-present":
                        raise CompatError("복원한 환경의 구조가 올바르지 않습니다.")
                if not absent(root_fd, ".engine-" + prefix + ".json"):
                    raise CompatError("복원 이름의 엔진 연결 정보가 변경되었습니다.")
                sync_restore_directories(dest, manifest)
                os.fsync(dest)
                publish(root_fd, temporary, prefix, dest)
        return {**summary(name, manifest), "prefix": prefix, "verification": "new-prefix-content-restored",
                "original_overwritten": False, "runtime_verified": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Mallow Compat offline Wine backup")
    sub = parser.add_subparsers(dest="action", required=True)
    create = sub.add_parser("create")
    create.add_argument("prefix")
    create.add_argument("name")
    create.add_argument("--confirm-offline", action="store_true")
    for action in ("inspect", "verify"):
        sub.add_parser(action).add_argument("name")
    restore = sub.add_parser("restore")
    restore.add_argument("name")
    restore.add_argument("prefix")
    restore.add_argument("--allow-links", action="store_true")
    args = parser.parse_args(argv)
    try:
        manager = BackupManager()
        if args.action == "create":
            result = manager.create(args.prefix, args.name, offline=args.confirm_offline)
        elif args.action == "inspect":
            result = manager.inspect(args.name)
        elif args.action == "verify":
            result = manager.verify(args.name)
        else:
            result = manager.restore(args.name, args.prefix, allow_links=args.allow_links)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (CompatError, OSError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
