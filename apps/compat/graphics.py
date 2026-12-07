# SPDX-License-Identifier: MIT
"""One-shot, read-only graphics DLL inventory and comparison.

Usage: python3 -B -m apps.compat.graphics --help
Never installs, launches, modifies a prefix, or trusts a filename as evidence.
"""
import argparse
from contextlib import ExitStack, contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import struct
import sys

from .core import CompatError, checked_prefix

FAMILIES = {
    "dxvk": ("d3d8.dll", "d3d9.dll", "d3d10core.dll", "d3d11.dll", "dxgi.dll"),
    "vkd3d-proton": ("d3d12.dll", "d3d12core.dll"),
}
REQUIRED = {"dxvk": FAMILIES["dxvk"][1:], "vkd3d-proton": FAMILIES["vkd3d-proton"]}
ARCHES = {"x86": (0x14c, 0x10b, 96), "x86_64": (0x8664, 0x20b, 112)}
SOURCE_DIR = {"dxvk": {"x86": "x32", "x86_64": "x64"},
              "vkd3d-proton": {"x86": "x86", "x86_64": "x64"}}
TARGET_DIR = {"win32": {"x86": "system32"},
              "wow64": {"x86": "syswow64", "x86_64": "system32"}}
MAX_FILE = 64 * 1024 * 1024
MAX_ENTRIES = 8192
CHUNK = 256 * 1024
MAX_PE_OFFSET = 16 * 1024 * 1024
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def validate_choice(family, arch, layout=None):
    if family not in FAMILIES or arch not in ARCHES:
        raise CompatError("지원하는 그래픽 계층과 CPU 아키텍처를 선택해 주세요.")
    if layout is not None and (layout not in TARGET_DIR or arch not in TARGET_DIR[layout]):
        raise CompatError("선택한 Wine 환경 레이아웃과 CPU 아키텍처가 일치하지 않습니다.")


def file_stamp(info):
    return (info.st_dev, info.st_ino, info.st_uid, info.st_mode, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def dir_stamp(info):
    return (info.st_dev, info.st_ino, info.st_uid, info.st_mode,
            info.st_mtime_ns, info.st_ctime_ns)


def root_path(value):
    if (not isinstance(value, str) or not value or len(value) > 4096
            or "\0" in value or not os.path.isabs(value)):
        raise CompatError("검사할 폴더의 절대 경로를 지정해 주세요.")
    path = Path(value)
    try:
        if path.is_symlink():
            raise CompatError("검사할 폴더 자체는 심볼릭 링크일 수 없습니다.")
        return path.resolve(strict=True)
    except (OSError, RuntimeError, ValueError) as exc:
        if isinstance(exc, CompatError):
            raise
        raise CompatError("검사할 폴더를 열 수 없습니다.") from exc


@contextmanager
def directory_view(path, parts, *, prefix=False):
    """Open only expected directory components, never follow their links."""
    with ExitStack() as stack:
        try:
            root = os.open(path, DIR_FLAGS)
            stack.callback(os.close, root)
            if prefix:
                info = os.fstat(root)
                if info.st_uid != os.getuid() or info.st_mode & 0o022:
                    raise CompatError("현재 사용자의 비공유 Wine 환경을 선택해 주세요.")
                try:
                    fcntl.flock(root, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError as exc:
                    raise CompatError("Wine 관리 작업이 진행 중입니다. 종료 후 다시 검사해 주세요.") from exc
            chain = [(None, path, root, dir_stamp(os.fstat(root)))]
            fd = root
            for part in parts:
                child = os.open(part, DIR_FLAGS, dir_fd=fd)
                stack.callback(os.close, child)
                chain.append((fd, part, child, dir_stamp(os.fstat(child))))
                fd = child
            yield fd
            for parent, name, child, before in chain:
                current = os.stat(name, dir_fd=parent, follow_symlinks=False)
                if dir_stamp(os.fstat(child)) != before or dir_stamp(current) != before:
                    raise CompatError("검사 중 폴더가 변경되었습니다. 다시 검사해 주세요.")
        except OSError as exc:
            raise CompatError("지정한 폴더 구조를 읽을 수 없습니다. 링크·권한·레이아웃을 확인해 주세요.") from exc


def pe_dll_arch(fd, size):
    """Minimal PE DLL structural hint, not a loader or signature verifier."""
    head = os.pread(fd, 64, 0)
    if len(head) != 64 or head[:2] != b"MZ":
        return None
    offset = struct.unpack_from("<I", head, 60)[0]
    if offset < 64 or offset > MAX_PE_OFFSET or offset + 26 > size:
        return None
    pe = os.pread(fd, 26, offset)
    if len(pe) != 26 or pe[:4] != b"PE\0\0":
        return None
    machine, sections = struct.unpack_from("<HH", pe, 4)
    optional, flags, magic = struct.unpack_from("<HHH", pe, 20)
    if not flags & 0x2000 or not flags & 0x0002 or not 1 <= sections <= 96:
        return None
    if offset + 24 + optional + 40 * sections > size:
        return None
    for arch, (expected_machine, expected_magic, minimum) in ARCHES.items():
        if machine == expected_machine and magic == expected_magic and optional >= minimum:
            return arch
    return None


def inspect_dll(fd, filename, arch):
    result = {"filename": filename, "status": "unreadable", "architecture": None,
              "size_bytes": None, "sha256": None}
    try:
        entry = os.stat(filename, dir_fd=fd, follow_symlinks=False)
        if stat.S_ISLNK(entry.st_mode):
            return dict(result, status="symlink-not-followed")
        if not stat.S_ISREG(entry.st_mode):
            return dict(result, status="not-regular")
        if entry.st_size > MAX_FILE:
            return dict(result, status="size-limit", size_bytes=entry.st_size)
        child = os.open(filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=fd)
        try:
            opened = os.fstat(child)
            if file_stamp(opened) != file_stamp(entry) or not stat.S_ISREG(opened.st_mode):
                return dict(result, status="changed-during-read")
            detected = pe_dll_arch(child, opened.st_size)
            result.update(size_bytes=opened.st_size, architecture=detected)
            digest = hashlib.sha256()
            total = 0
            if detected == arch:
                while total < opened.st_size:
                    chunk = os.read(child, min(CHUNK, opened.st_size - total))
                    if not chunk:
                        break
                    digest.update(chunk)
                    total += len(chunk)
            current = os.stat(filename, dir_fd=fd, follow_symlinks=False)
            if (file_stamp(os.fstat(child)) != file_stamp(opened)
                    or file_stamp(current) != file_stamp(opened)
                    or (detected == arch and total != opened.st_size)):
                return dict(result, status="changed-during-read", sha256=None)
            if detected is None:
                return dict(result, status="not-supported-pe-dll")
            if detected != arch:
                return dict(result, status="wrong-architecture")
            return dict(result, status="pe-dll-hint", sha256=digest.hexdigest())
        finally:
            os.close(child)
    except OSError:
        return result


def scan_directory(fd, names, arch):
    candidates = {name: [] for name in names}
    with os.scandir(fd) as entries:
        for count, entry in enumerate(entries, 1):
            if count > MAX_ENTRIES:
                raise CompatError("그래픽 라이브러리 폴더 항목 수가 한도를 초과했습니다.")
            key = entry.name.casefold()
            if key in candidates:
                candidates[key].append(entry.name)
    records = {}
    for name, matches in candidates.items():
        if len(matches) == 1:
            records[name] = inspect_dll(fd, matches[0], arch)
        else:
            records[name] = {"filename": name, "status": "missing" if not matches else "ambiguous-case",
                             "architecture": None, "size_bytes": None, "sha256": None}
    return records


def complete(records, family):
    return all(records[name]["status"] == "pe-dll-hint" for name in REQUIRED[family])


def source_inventory(family, arch, source):
    validate_choice(family, arch)
    root = root_path(source)
    with directory_view(root, (SOURCE_DIR[family][arch],)) as fd:
        records = scan_directory(fd, FAMILIES[family], arch)
    return {"family": family, "architecture": arch, "complete_required_hints": complete(records, family),
            "files": records, "verification": "bounded-pe-header-and-sha256-only",
            "version": None, "trusted": False}


def prefix_inventory(family, arch, prefix, layout):
    validate_choice(family, arch, layout)
    root = root_path(checked_prefix(prefix))
    names = FAMILIES[family] + (("dxgi.dll",) if family == "vkd3d-proton" else ())
    parts = ("drive_c", "windows", TARGET_DIR[layout][arch])
    with directory_view(root, parts, prefix=True) as fd:
        records = scan_directory(fd, names, arch)
    return {"family": family, "architecture": arch, "declared_layout": layout,
            "relative_directory": "/".join(parts), "complete_required_hints": complete(records, family),
            "files": records, "verification": "bounded-pe-header-and-sha256-only",
            "version": None, "active_renderer": None}


def compare_libraries(family, arch, source, prefix, layout):
    reference = source_inventory(family, arch, source)
    installed = prefix_inventory(family, arch, prefix, layout)
    rows = {}
    for name, src in reference["files"].items():
        dst = installed["files"][name]
        if src["status"] != "pe-dll-hint":
            status = "source-not-verified"
        elif dst["status"] == "missing":
            status = "missing-at-target"
        elif dst["status"] != "pe-dll-hint":
            status = "target-not-verified"
        elif src["sha256"] == dst["sha256"]:
            status = "same-bytes-observed"
        else:
            status = "different-bytes-observed"
        rows[name] = {"status": status, "source": src, "target": dst}
    all_required_match = all(rows[name]["status"] == "same-bytes-observed" for name in REQUIRED[family])
    result = {"family": family, "architecture": arch, "declared_layout": layout,
              "relative_directory": installed["relative_directory"],
              "source_complete_required_hints": reference["complete_required_hints"],
              "required_files_match_reference": all_required_match,
              "files": rows, "writes_performed": False, "safe_to_install": False,
              "verification": "separate-read-only-byte-snapshots",
              "warning": "파일 일치 여부만 확인했습니다. 설치·신뢰·버전·실제 렌더러 사용·유휴 상태는 확인되지 않았습니다."}
    if family == "vkd3d-proton":
        result["dxgi_dependency"] = {"file": installed["files"]["dxgi.dll"],
                                     "verification": "presence-hint-only",
                                     "compatible_dxvk_dxgi_confirmed": False}
    return result


def install_plan(family, arch, source, prefix, layout):
    """Classify a future transaction; do not generate executable commands."""
    comparison = compare_libraries(family, arch, source, prefix, layout)
    actions = []
    for name, record in comparison["files"].items():
        status = record["status"]
        if name not in REQUIRED[family] and record["source"]["status"] == "missing":
            action = "skip-optional-absent"
        else:
            action = {
                "same-bytes-observed": "preserve",
                "missing-at-target": "candidate-copy-missing",
                "different-bytes-observed": "blocked-replacement-needs-backup",
                "target-not-verified": "blocked-target-unknown",
                "source-not-verified": "blocked-source-unknown",
            }[status]
        actions.append({"dll": name, "action": action,
                        "candidate_bytes": record["source"]["size_bytes"] if action == "candidate-copy-missing" else 0})
    blocked = sum(item["action"].startswith("blocked-") for item in actions)
    missing = sum(item["action"] == "candidate-copy-missing" for item in actions)
    # Even all-matching D3D12 files do not establish a compatible DXGI.
    dependency_unverified = family == "vkd3d-proton"
    status = ("blocked" if blocked or dependency_unverified else
              "review-required" if missing else "no-copy-needed-in-snapshot")
    return {**comparison, "operation": "preview-only", "status": status,
            "actions": actions, "blocked_count": blocked,
            "candidate_copy_bytes": sum(item["candidate_bytes"] for item in actions),
            "dependency_unverified": dependency_unverified,
            "approval": "not-granted", "execution_supported": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Mallow Compat graphics library inspection (no writes)")
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("source", "prefix", "compare", "plan"):
        cmd = sub.add_parser(action)
        cmd.add_argument("family", choices=tuple(FAMILIES))
        cmd.add_argument("--arch", choices=tuple(ARCHES), required=True)
        if action in ("source", "compare", "plan"):
            cmd.add_argument("--source", required=True, help="absolute extracted release root")
        if action in ("prefix", "compare", "plan"):
            cmd.add_argument("--prefix", required=True)
            cmd.add_argument("--layout", choices=tuple(TARGET_DIR), required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == "source":
            result = source_inventory(args.family, args.arch, args.source)
        elif args.action == "prefix":
            result = prefix_inventory(args.family, args.arch, args.prefix, args.layout)
        elif args.action == "compare":
            result = compare_libraries(args.family, args.arch, args.source, args.prefix, args.layout)
        else:
            result = install_plan(args.family, args.arch, args.source, args.prefix, args.layout)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except CompatError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
