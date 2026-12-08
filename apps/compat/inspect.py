# SPDX-License-Identifier: MIT
"""Bounded local header inspection. No execution, extraction, or trust claims."""
from contextlib import ExitStack
import os
from pathlib import Path
import platform
import stat
import struct

from .core import CompatError
from .binary_details import pe_details, elf_details, dependency_hints
from .identity import file_stamp

PE_MACHINE = {0x14c: "x86", 0x8664: "x86_64", 0x1c0: "arm", 0x1c4: "arm",
              0xaa64: "aarch64", 0xa641: "arm64ec", 0xa64e: "arm64x"}
ELF_MACHINE = {3: "x86", 4: "m68k", 20: "powerpc", 21: "powerpc64",
               22: "s390", 40: "arm", 43: "sparc64", 62: "x86_64",
               183: "aarch64", 243: "riscv", 258: "loongarch"}
APK_ABI = {"armeabi-v7a", "arm64-v8a", "x86", "x86_64", "riscv64", "armeabi"}
MAX_CENTRAL = 4 * 1024 * 1024
MAX_ENTRIES = 10000


def apk_details(stream, size):
    """Only inspect the bounded central directory; never decompress members.

    Standard single-disk ZIP only. ZIP64 or noncanonical layout is unknown.
    A manifest filename is not proof of a valid/signed Android application.
    """
    tail_size = min(size, 65557)
    stream.seek(size - tail_size)
    tail = stream.read(tail_size)
    if len(tail) != tail_size:
        return None
    # The ZIP comment is arbitrary bytes and can contain an EOCD signature.
    # Only a record whose declared comment reaches EOF is a candidate.
    # Refuse ambiguity rather than choosing between multiple such records.
    index = None
    candidate = tail.rfind(b"PK\x05\x06")
    while candidate >= 0:
        if (len(tail) - candidate >= 22
                and candidate + 22 + struct.unpack_from("<H", tail, candidate + 20)[0] == len(tail)):
            if index is not None:
                return None
            index = candidate
        candidate = tail.rfind(b"PK\x05\x06", 0, candidate)
    if index is None:
        return None
    disk, central_disk, entries_disk, entries, central_size, offset, comment = struct.unpack_from("<4H2IH", tail, index + 4)
    if (index + 22 + comment != len(tail) or disk or central_disk
            or entries != entries_disk or entries > MAX_ENTRIES
            or central_size > MAX_CENTRAL or offset + central_size != size - tail_size + index
            or entries == 65535 or offset == 0xffffffff or central_size == 0xffffffff):
        return None
    # Parse a bounded copy of the central directory ourselves. Reopening the
    # archive with ZipFile could reread a changed EOCD or ZIP64 locator.
    stream.seek(offset)
    central = stream.read(central_size)
    if len(central) != central_size:
        return None
    pos = 0
    manifest_count = 0
    abis = set()
    for _ in range(entries):
        if pos + 46 > len(central) or central[pos:pos + 4] != b"PK\x01\x02":
            return None
        flags = struct.unpack_from("<H", central, pos + 8)[0]
        name_size, extra_size, comment_size, disk_start = struct.unpack_from("<4H", central, pos + 28)
        local_offset = struct.unpack_from("<I", central, pos + 42)[0]
        next_pos = pos + 46 + name_size + extra_size + comment_size
        if not name_size or next_pos > len(central) or disk_start or local_offset >= offset:
            return None
        name_bytes = central[pos + 46:pos + 46 + name_size]
        try:
            name = name_bytes.decode("utf-8" if flags & 0x800 else "cp437")
        except UnicodeError:
            return None
        if "\0" in name:
            return None
        if name == "AndroidManifest.xml":
            manifest_count += 1
        parts = name.split("/")
        if len(parts) == 3 and parts[0] == "lib" and parts[1] in APK_ABI and parts[2].endswith(".so"):
            abis.add(parts[1])
        pos = next_pos
    return sorted(abis) if pos == len(central) and manifest_count == 1 else None


def inspect_file(value, host=None):
    if not isinstance(value, str) or not value or len(value) > 4096 or "\0" in value:
        raise CompatError("파일 경로를 확인해 주세요.")
    try:
        selected = Path(value).expanduser()
        path = selected.resolve(strict=True)
        with ExitStack() as stack:
            # Pin and classify before opening for payload I/O, as the native
            # file readers do. A device or FIFO is never opened for reading.
            pinned = os.open(path, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
            stack.callback(os.close, pinned)
            info = os.fstat(pinned)
            if not stat.S_ISREG(info.st_mode):
                raise CompatError("일반 파일만 검사할 수 있습니다.")
            stamp = file_stamp(info)
            fd = os.open(f'/proc/self/fd/{pinned}', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
            stack.callback(os.close, fd)
            stream = stack.enter_context(os.fdopen(fd, "rb", closefd=False))
            if file_stamp(os.fstat(fd)) != stamp:
                raise CompatError("검사 중 파일이 바뀌었습니다. 다시 선택해 주세요.")
            head = stream.read(64)
            kind, architecture, candidate, abis = "unknown", None, None, None
            elf_class, elf_byte_order = None, None
            dependencies = None
            if head[:2] == b"MZ":
                kind = "mz-unclassified"
                if len(head) >= 64:
                    offset = struct.unpack_from("<I", head, 60)[0]
                    if 64 <= offset <= info.st_size - 24 and offset <= 16 * 1024 * 1024:
                        stream.seek(offset)
                        pe = stream.read(24)
                        if len(pe) == 24 and pe[:4] == b"PE\0\0":
                            kind, candidate = "windows-pe", "wine"
                            architecture = PE_MACHINE.get(struct.unpack_from("<H", pe, 4)[0], "unknown")
                            dependencies = pe_details(stream, info.st_size, offset)
            elif head[:8] == bytes.fromhex("d0cf11e0a1b11ae1"):
                kind = "compound-file"
                if path.suffix.lower() == ".msi":
                    candidate = "wine"
            elif head[:4] == b"\x7fELF" and len(head) >= 20 and head[4] in (1, 2) and head[5] in (1, 2):
                elf_class = 32 if head[4] == 1 else 64
                elf_byte_order = "little" if head[5] == 1 else "big"
                machine = int.from_bytes(head[18:20], elf_byte_order)
                architecture = ELF_MACHINE.get(machine, "unknown")
                kind = "elf"
                if head[8:11] in (b"AI\x01", b"AI\x02"):
                    kind, candidate = "appimage", "appimage"
                else:
                    dependencies = elf_details(stream, info.st_size)
            elif (len(head) >= 8 and head[:3] in (b"FWS", b"CWS", b"ZWS")
                  and head[3] > 0 and struct.unpack_from("<I", head, 4)[0] >= 8):
                kind, candidate = "flash-swf", "ruffle"
            elif head[:8] == b"\x00asm\x01\x00\x00\x00":
                kind, candidate = "wasm-module", "wasmtime"
            elif head[:4] == b"PK\x03\x04":
                kind = "zip"
                if path.suffix.lower() == ".apk":
                    abis = apk_details(stream, info.st_size)
                    if abis is not None:
                        kind, candidate = "apk-candidate", "apk"
            # A pinned inode alone does not prove the selected pathname still
            # refers to it. Reject observed parent/alias replacement as well.
            if (file_stamp(os.fstat(fd)) != stamp or selected.resolve(strict=True) != path
                    or file_stamp(os.lstat(path)) != stamp):
                raise CompatError("검사 중 파일이 바뀌었습니다. 다시 선택해 주세요.")
    except (OSError, RuntimeError, ValueError) as exc:
        if isinstance(exc, CompatError):
            raise
        raise CompatError("선택한 파일을 검사할 수 없습니다.") from exc
    host = host or platform.machine().lower()
    host = {"amd64": "x86_64", "arm64": "aarch64", "i386": "x86", "i686": "x86"}.get(host, host)
    if kind == "apk-candidate":
        dependencies = {"kind": "apk", "status": "parsed", "abis": abis, "host": host}
    if dependencies is not None:
        from .components import candidates
        dependencies = dict(dependencies, hints=dependency_hints(dependencies),
                            component_candidates=candidates(dependencies),
                            verification="direct-metadata-only")
    relation = "unknown"
    if architecture and architecture != "unknown":
        relation = "same-architecture" if architecture == host else "different-architecture"
    expected = {"windows-pe": {".exe"}, "compound-file": {".msi"},
                "appimage": {".appimage"}, "apk-candidate": {".apk"},
                "flash-swf": {".swf"}, "wasm-module": {".wasm"}}
    return {"format": kind, "architecture": architecture, "host_architecture": host,
            "architecture_relation": relation, "android_native_abis": abis,
            "elf_class": elf_class, "elf_byte_order": elf_byte_order,
            "engine_candidate": candidate, "dependencies": dependencies,
            "extension_matches": path.suffix.lower() in expected[kind] if kind in expected else None,
            "verification": "header-hints-only",
            "warning": "파일 형식과 CPU 힌트입니다. 서명·안전성·설치·호환성은 검증하지 않았습니다."}
