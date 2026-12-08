# SPDX-License-Identifier: MIT
"""Explicit bounded, no-follow Wine Program Files candidate scan."""
import os
from pathlib import Path
import stat
import unicodedata

from apps.compat.core import CompatError, checked_prefix
from apps.compat.identity import optional_fingerprint

MAX_ENTRIES = 6000
MAX_DEPTH = 6
MAX_PE_OFFSET = 65536
FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def safe_name(name):
    return not any(unicodedata.category(ch) in ("Cc", "Cf", "Cs") for ch in name)


def pe_fingerprint(directory, name, path):
    # Open the actual file relative to the already-pinned directory.
    pinned = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=directory)
    try:
        info = os.fstat(pinned)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            return None
        fingerprint = (path, info.st_dev, info.st_ino, info.st_uid, info.st_mode,
                       info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        fd = os.open(f"/proc/self/fd/{pinned}", os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            header = os.pread(fd, 64, 0)
            if len(header) != 64 or header[:2] != b"MZ":
                return None
            offset = int.from_bytes(header[60:64], "little")
            if not 64 <= offset <= MAX_PE_OFFSET or os.pread(fd, 4, offset) != b"PE\0\0":
                return None
            after = os.fstat(fd)
            if (after.st_dev, after.st_ino, after.st_uid, after.st_mode,
                    after.st_size, after.st_mtime_ns, after.st_ctime_ns) != fingerprint[1:]:
                return None
            return fingerprint if optional_fingerprint(path) == fingerprint else None
        finally:
            os.close(fd)
    finally:
        os.close(pinned)


def discover_wine(prefix, *, limit=MAX_ENTRIES):
    if not isinstance(prefix, str) or not os.path.isabs(prefix) or not safe_name(prefix):
        raise CompatError("Wine 환경의 절대 경로를 선택해 주세요.")
    if type(limit) is not int or not 1 <= limit <= MAX_ENTRIES:
        raise CompatError("탐색 한도를 확인해 주세요.")
    prefix = checked_prefix(prefix)
    prefix_fp = optional_fingerprint(prefix, directory=True)
    if prefix_fp is None:
        raise CompatError("Wine 환경을 확인하지 못했습니다.")
    count, invalid, limited = 0, 0, False
    apps = []

    def walk(fd, folder, depth):
        nonlocal count, invalid, limited
        with os.scandir(fd) as entries:
            for entry in entries:
                if count >= limit:
                    limited = True
                    return
                count += 1
                path = str(Path(folder) / entry.name)
                if not safe_name(entry.name) or len(path) > 4096:
                    invalid += 1
                    continue
                try:
                    info = entry.stat(follow_symlinks=False)
                    if info.st_uid != os.getuid():
                        continue
                    if stat.S_ISDIR(info.st_mode):
                        if depth >= MAX_DEPTH:
                            limited = True
                            continue
                        child = os.open(entry.name, FLAGS, dir_fd=fd)
                        try:
                            walk(child, path, depth + 1)
                        finally:
                            os.close(child)
                    elif stat.S_ISREG(info.st_mode) and entry.name.lower().endswith(".exe"):
                        fingerprint = pe_fingerprint(fd, entry.name, path)
                        if fingerprint is not None:
                            apps.append({"name": Path(entry.name).stem[:120] or entry.name[:120],
                                         "engine": "wine", "target": path, "prefix": prefix,
                                         "file_identity": list(fingerprint),
                                         "prefix_identity": list(prefix_fp)})
                except (OSError, ValueError, RuntimeError):
                    invalid += 1

    try:
        root = os.open(prefix, FLAGS)
        try:
            drive = os.open("drive_c", FLAGS, dir_fd=root)
            try:
                for name in ("Program Files", "Program Files (x86)"):
                    try:
                        folder = os.open(name, FLAGS, dir_fd=drive)
                    except FileNotFoundError:
                        continue
                    except OSError:
                        invalid += 1
                        continue
                    try:
                        walk(folder, str(Path(prefix) / "drive_c" / name), 0)
                    finally:
                        os.close(folder)
            finally:
                os.close(drive)
        finally:
            os.close(root)
    except OSError as exc:
        raise CompatError("Wine drive_c 폴더를 읽을 수 없습니다.") from exc
    if optional_fingerprint(prefix, directory=True) != prefix_fp:
        raise CompatError("Wine 환경이 변경되었습니다. 다시 조회해 주세요.")
    return {"source": "wine", "status": "file-candidates", "apps": sorted(
            apps, key=lambda x: (x["name"].casefold(), x["target"])), "limited": limited,
            "invalid_count": invalid, "verification": "pe-header-only"}


def register_wine(store, row):
    current = discover_wine(row["prefix"])
    found = next((item for item in current["apps"] if item["target"] == row["target"]), None)
    if found is None or found != row:
        raise CompatError("탐색한 파일이나 Wine 환경이 변경되었습니다. 다시 조회해 주세요.")
    return store.add(found["name"], "wine", found["target"], found["prefix"],
                     reuse_existing=True, expected_file_identity=found["file_identity"],
                     expected_prefix_identity=found["prefix_identity"])
