# SPDX-License-Identifier: MIT
"""Explicit, side-effect-free launch planning for optional installed runtimes.

A plan is not an app compatibility result or a security sandbox.
"""
from contextlib import nullcontext
from dataclasses import dataclass
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys

from .identity import file_stamp, optional_fingerprint


class CompatError(ValueError):
    """A user-actionable planning error."""


def strict_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise CompatError("저장된 앱 정보에 중복 항목이 있습니다.")
        result[key] = value
    return result


@dataclass(frozen=True)
class Runtime:
    command: str
    description: str


RUNTIMES = {
    "wine": Runtime("wine", "Windows EXE/MSI; selected Wine prefix"),
    "android": Runtime("waydroid", "Installed Android package"),
    "apk": Runtime("waydroid", "Explicit APK installation"),
    "flatpak": Runtime("flatpak", "Installed Flatpak application"),
    "flatpak-user": Runtime("flatpak", "Exact per-user Flatpak app ref"),
    "flatpak-system": Runtime("flatpak", "Exact default system Flatpak app ref"),
    "snap": Runtime("snap", "Installed Snap application"),
    "steam": Runtime("steam", "Steam app; Steam selects native/Proton"),
    "appimage": Runtime("", "Executable local AppImage"),
    "native-elf": Runtime("", "Direct executable Linux ELF for the exact host CPU"),
    "java": Runtime("java", "Executable Java JAR"),
    "dotnet": Runtime("dotnet", "Framework-dependent .NET application DLL"),
    "mono": Runtime("mono", "Mono-compatible managed EXE"),
    "python": Runtime("python3", "Explicit Python 3 script"),
    "node": Runtime("node", "Explicit Node.js script"),
    "ruby": Runtime("ruby", "Explicit Ruby script"),
    "perl": Runtime("perl", "Explicit Perl script"),
    "lua": Runtime("lua", "Explicit Lua script"),
    "php": Runtime("php", "Explicit PHP CLI script"),
    "tcl": Runtime("tclsh", "Explicit Tcl script"),
    "r": Runtime("Rscript", "Explicit R script"),
    "ruffle": Runtime("ruffle", "Local Flash SWF via Ruffle desktop"),
    "love": Runtime("love", "Packaged LÖVE game"),
    "wasmtime": Runtime("wasmtime", "Standalone WebAssembly/WASI module"),
    "dosbox": Runtime("dosbox", "Legacy DOS EXE/COM"),
    "scummvm": Runtime("scummvm", "Configured ScummVM target"),
    "box64": Runtime("box64", "x86_64 Linux ELF via CPU translation"),
    "fex": Runtime("FEXInterpreter", "x86/x86_64 Linux ELF via FEX"),
    "bottles": Runtime("bottles-cli", "Configured Bottles program"),
    "bottles-flatpak": Runtime("flatpak", "Configured Bottles program via Flatpak"),
    "distrobox": Runtime("distrobox", "Command in a configured Distrobox"),
}
# Match machine, ELF class and byte order, not the filename or host CPU.
QEMU_ELF = {
    "qemu-i386": ("x86", 32),
    "qemu-x86_64": ("x86_64", 64),
    "qemu-arm": ("arm", 32),
    "qemu-aarch64": ("aarch64", 64),
    "qemu-riscv32": ("riscv", 32),
    "qemu-riscv64": ("riscv", 64),
    "qemu-ppc": ("powerpc", 32),
    "qemu-ppc64": ("powerpc64", 64),
    "qemu-ppc64le": ("powerpc64", 64),
    "qemu-s390x": ("s390", 64),
    "qemu-m68k": ("m68k", 32),
    "qemu-sparc64": ("sparc64", 64),
    "qemu-loongarch64": ("loongarch", 64),
}
BIG_ENDIAN_ENGINES = {"qemu-ppc", "qemu-ppc64", "qemu-s390x", "qemu-m68k", "qemu-sparc64"}
RUNTIMES.update({engine: Runtime(engine, f"{arch} {bits}-bit Linux ELF via QEMU user-mode")
                 for engine, (arch, bits) in QEMU_ELF.items()})
CPU_ELF = {
    "box64": {("x86_64", 64)},
    "fex": {("x86", 32), ("x86_64", 64)},
    **{engine: {pair} for engine, pair in QEMU_ELF.items()},
}
SCOPED_ENGINES = {"bottles", "bottles-flatpak", "distrobox"}
# The last argument of each file launch plan is its canonical target;
# the catalog uses the same registry to persist target identity.
FILE_RUNTIME_ARGS = {
    "java": ({".jar"}, ("-jar",)),
    "dotnet": ({".dll"}, ("exec",)),
    "mono": ({".exe"}, ()),
    "python": ({".py", ".pyw"}, ()),
    "node": ({".js", ".mjs", ".cjs"}, ()),
    "ruby": ({".rb"}, ()),
    "perl": ({".pl"}, ()),
    "lua": ({".lua"}, ()),
    "php": ({".php"}, ("-f",)),
    "tcl": ({".tcl"}, ()),
    "r": ({".r"}, ()),
    "ruffle": ({".swf"}, ()),
    "love": ({".love"}, ()),
    "wasmtime": ({".wasm"}, ("run",)),
    "dosbox": ({".exe", ".com"}, ()),
}
FILE_ENGINES = {"wine", "appimage", "native-elf"} | set(CPU_ELF) | set(FILE_RUNTIME_ARGS)
OPTIONAL = {
    "gamescope": "gamescope",
    "qemu": "qemu-system-x86_64",
    "rdp": "sdl-freerdp3",
}
SUFFIXES = {".exe": "wine", ".msi": "wine", ".apk": "apk",
            ".appimage": "appimage", ".jar": "java"}
PACKAGE = re.compile(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+")
FLATPAK = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*\.[A-Za-z_][A-Za-z0-9_-]*")
SNAP = re.compile(r"[a-z0-9][a-z0-9-]*(?:\.[a-z0-9][a-z0-9-]*)?")
STEAM = re.compile(r"[1-9][0-9]{0,9}")
SCUMMVM = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}")
SCOPE_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}")
BOTTLES_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_. -]{0,127}")


@dataclass(frozen=True)
class Plan:
    engine: str
    operation: str
    argv: tuple
    environment: tuple = ()
    identities: tuple = ()
    wine_engine_dir: str = None
    arguments: tuple = ()
    cwd: str = None
    python_venv: str = None

    def public(self):
        return {"engine": self.engine, "operation": self.operation,
                "argv": list(self.argv + self.arguments), "environment": dict(self.environment),
                **({"cwd": self.cwd} if self.cwd else {}),
                **({"python_venv": self.python_venv} if self.python_venv else {}),
                **({"wine_engine_dir": self.wine_engine_dir} if self.wine_engine_dir else {}),
                "verification": "not-tested",
                "identity_snapshot": "captured" if self.identities and all(x[2] is not None for x in self.identities) else "incomplete",
                "warning": "실행 요청은 앱 호환성 또는 보안 격리를 보장하지 않습니다."}


def command(name, lookup):
    value = lookup(name)
    if not isinstance(value, str) or not os.path.isabs(value):
        raise CompatError(f"{name} 실행 파일을 찾지 못했습니다. 신뢰하는 배포판 패키지로 설치해 주세요.")
    return value


def command_status(name, lookup):
    value = lookup(name)
    return "command-found" if isinstance(value, str) and os.path.isabs(value) else "command-missing"


def probe(lookup=shutil.which):
    """Check PATH only; never start a session, service, or installer."""
    # Adapters share executables. Keep hits and misses for this probe only.
    statuses = {}

    def status(name):
        if name not in statuses:
            statuses[name] = command_status(name, lookup)
        return statuses[name]

    return {
        "engines": {key: {"status": status(spec.command) if spec.command else "file-required",
                          "description": spec.description}
                    for key, spec in RUNTIMES.items()},
        "future": {key: {"status": status(name), "adapter": "not-implemented"}
                   for key, name in OPTIONAL.items()},
        "verification": "presence-only",
    }


def checked_file(value, suffixes):
    if not isinstance(value, str) or not value or len(value) > 4096 or "\0" in value:
        raise CompatError("파일 경로를 확인해 주세요.")
    try:
        path = Path(value).expanduser().resolve(strict=True)
        info = path.stat()
    except (OSError, RuntimeError, ValueError) as exc:
        raise CompatError("선택한 파일을 읽을 수 없습니다.") from exc
    if not stat.S_ISREG(info.st_mode) or (suffixes is not None and path.suffix.lower() not in suffixes):
        raise CompatError("지원되는 확장자의 일반 파일을 선택해 주세요.")
    if not os.access(path, os.R_OK):
        raise CompatError("선택한 파일에 읽기 권한이 없습니다.")
    return path


def checked_prefix(value):
    if not isinstance(value, str) or not value or len(value) > 4096 or "\0" in value:
        raise CompatError("Wine에는 명시적으로 선택한 전용 prefix 폴더가 필요합니다.")
    try:
        path = Path(value).expanduser()
        if path.is_symlink():
            raise CompatError("Wine prefix 자체는 심볼릭 링크일 수 없습니다.")
        path = path.resolve(strict=True)
        info = path.stat()
    except (OSError, RuntimeError) as exc:
        raise CompatError("Wine prefix 폴더가 없습니다. 사용자 전용 폴더를 먼저 만들어 주세요.") from exc
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & 0o022 or not os.access(path, os.R_OK | os.W_OK | os.X_OK)):
        raise CompatError("현재 사용자가 소유한 쓰기 가능한 비공유 Wine prefix를 선택해 주세요.")
    return str(path)


def checked_appimage(path):
    # Pin metadata before opening file contents; never activate a substituted device.
    pinned = fd = None
    try:
        pinned = os.open(path, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
        info = os.fstat(pinned)
        if not stat.S_ISREG(info.st_mode):
            raise CompatError("일반 AppImage 파일이 필요합니다.")
        evidence = (str(path), *file_stamp(info))
        fd = os.open(f"/proc/self/fd/{pinned}", os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        if file_stamp(os.fstat(fd)) != evidence[1:]:
            raise CompatError("검사 중 파일이 바뀌었습니다. 다시 선택해 주세요.")
        header = os.pread(fd, 12, 0)
        if header[:4] != b"\x7fELF" or header[8:11] not in (b"AI\x01", b"AI\x02"):
            raise CompatError("AppImage 헤더를 확인하지 못했습니다.")
        if not os.access(path, os.X_OK):
            raise CompatError("AppImage 실행 권한이 없습니다. 신뢰하는 파일인지 확인 후 직접 부여해 주세요.")
        if (file_stamp(os.fstat(fd)) != evidence[1:]
                or optional_fingerprint(path) != evidence):
            raise CompatError("검사 중 파일이 바뀌었습니다. 다시 선택해 주세요.")
        return evidence
    except OSError as exc:
        raise CompatError("AppImage 헤더를 읽을 수 없습니다.") from exc
    finally:
        if fd is not None:
            os.close(fd)
        if pinned is not None:
            os.close(pinned)


def valid_id(pattern, target):
    if not isinstance(target, str) or not 0 < len(target) <= 255 or not pattern.fullmatch(target):
        raise CompatError("지원되는 앱 ID 형식을 확인해 주세요.")
    return target


def scoped_target(engine, target):
    if not isinstance(target, str) or len(target) > 257:
        raise CompatError("환경/프로그램 형식으로 지정해 주세요.")
    parts = target.split("/")
    if len(parts) != 2:
        raise CompatError("환경/프로그램 형식으로 지정해 주세요.")
    pattern = SCOPE_NAME if engine == "distrobox" else BOTTLES_NAME
    if any(not pattern.fullmatch(part) or part != part.strip() for part in parts):
        raise CompatError("환경 및 프로그램 이름을 확인해 주세요.")
    return tuple(parts)


def matching_cpu(engine, evidence):
    byte_order = "big" if engine in BIG_ENDIAN_ENGINES else "little"
    return (evidence["format"] == "elf"
            and evidence["elf_byte_order"] == byte_order
            and (evidence["architecture"], evidence["elf_class"]) in CPU_ELF[engine])


def valid_flatpak_ref(target):
    if not isinstance(target, str) or len(target) > 512:
        raise CompatError("Flatpak 앱 ref 형식을 확인해 주세요.")
    parts = target.split("/")
    if len(parts) != 4 or parts[0] != "app":
        raise CompatError("app/ID/ARCH/BRANCH 형식으로 앱을 선택해 주세요.")
    valid_id(FLATPAK, parts[1])
    for item in parts[2:]:
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", item) or item in (".", ".."):
            raise CompatError("Flatpak 아키텍처 또는 브랜치를 확인해 주세요.")
    return target


def guarded_plan(engine, operation, argv, environment=(), *, target=None, prefix=None):
    paths = [(argv[0], False)]
    if target is not None and str(target) != argv[0]:
        paths.append((str(target), False))
    if prefix is not None:
        paths.append((str(prefix), True))
    identities = tuple((path, directory, optional_fingerprint(path, directory))
                       for path, directory in paths)
    return Plan(engine, operation, argv, environment, identities)


def validate_plan_identity(plan):
    if not plan.identities:
        raise CompatError("실행 환경을 다시 확인해 주세요.")
    for path, directory, expected in plan.identities:
        if expected is None or optional_fingerprint(path, directory) != expected:
            raise CompatError("실행 파일 또는 환경이 바뀌었습니다. 다시 확인하고 실행해 주세요.")
    if plan.arguments or plan.cwd is not None or plan.python_venv is not None:
        from .launch_profile import capture, profile_from_plan
        value, rows = capture(plan.engine, profile_from_plan(plan))
        if (plan.operation != "launch" or value != profile_from_plan(plan)
                or any(row not in plan.identities for row in rows)):
            raise CompatError("앱 실행 설정이 변경되었습니다.")
        if value.venv is not None and (len(plan.argv) != 4 or plan.argv[:3] !=
                                      (str(Path(value.venv) / "bin/python"), "-E", "-s")):
            raise CompatError("Python 가상환경 실행 계획이 변경되었습니다.")
    if plan.engine == "wine":
        checked_prefix(dict(plan.environment).get("WINEPREFIX"))
    if plan.engine == "native-elf":
        from .elf_launch import native_identities
        if (len(plan.argv) != 1
                or not all(row in plan.identities for row in native_identities(Path(plan.argv[0])))):
            raise CompatError("호스트 ELF 실행 계획이 변경되었습니다.")
    if plan.engine in QEMU_ELF and "QEMU_LD_PREFIX" in dict(plan.environment):
        from .elf_launch import sysroot_identities
        if len(plan.argv) != 4:
            raise CompatError("게스트 sysroot 실행 계획이 올바르지 않습니다.")
        root, captured = sysroot_identities(Path(plan.argv[-1]), dict(plan.environment)["QEMU_LD_PREFIX"])
        if plan.argv[1:3] != ("-L", root) or not all(row in plan.identities for row in captured):
            raise CompatError("게스트 sysroot 실행 계획이 변경되었습니다.")


def route_guidance(path, evidence, candidates):
    """Suggest a route to review, not a launch, readiness or performance result."""
    by_engine = {row["engine"]: row for row in candidates}

    def no_suggestion(reason, message):
        return {"engine": None, "basis": "none", "reason": reason, "message": message}

    def suggest(engine, basis, reason, message):
        row = by_engine[engine]
        if row["status"] == "command-missing":
            message += " 엔진 명령이 없습니다. 설치 안내를 확인하세요."
            if engine == "wine":
                message += " 연결된 Wine 환경은 별도로 확인할 수 있습니다."
        return {**row, "basis": basis, "reason": reason, "message": message}

    kind = evidence["format"]
    if evidence["extension_matches"] is False:
        return no_suggestion("extension-mismatch",
                             "파일 헤더와 확장자가 일치하지 않습니다. 자동 추천하지 않습니다.")

    # Header evidence outranks extension-only alternatives. For example a
    # missing Wine command must not make an arbitrary PE look like a DOS app.
    engine = evidence["engine_candidate"]
    if engine in by_engine:
        if engine == "appimage" and not os.access(path, os.X_OK):
            return suggest(engine, "header-hint", "executable-permission-required",
                           "AppImage 헤더가 확인되지만 실행 권한이 없습니다.")
        messages = {
            "wine": "Windows 형식 힌트입니다. Wine 환경과 CPU·라이브러리 지원을 확인하세요.",
            "apk": "Android APK 후보입니다. Waydroid 환경을 확인하세요. 설치 작업이며 앱 실행은 별도입니다.",
            "appimage": "AppImage 형식 힌트입니다. CPU·실행 권한·FUSE 조건을 확인하세요.",
            "ruffle": "Flash 헤더 힌트입니다. Ruffle의 ActionScript 지원을 확인하세요.",
            "wasmtime": "WebAssembly 모듈 헤더 힌트입니다. WASI 및 필요한 import를 확인하세요.",
        }
        return suggest(engine, "header-hint", "format-match", messages[engine])

    if kind == "elf":
        # Compare known host CPU/class/byte order families. A same-family
        # 32-bit guest may be executable natively, depending on host support.
        host = evidence["host_architecture"]
        native = {
            "x86_64": {("x86_64", 64, "little"), ("x86", 32, "little")},
            "x86": {("x86", 32, "little")},
            "aarch64": {("aarch64", 64, "little"), ("arm", 32, "little")},
            "arm": {("arm", 32, "little")},
            "armv7l": {("arm", 32, "little")},
            "ppc": {("powerpc", 32, "big")},
            "ppc64": {("powerpc64", 64, "big"), ("powerpc", 32, "big")},
            "ppc64le": {("powerpc64", 64, "little")},
            "s390x": {("s390", 64, "big")},
            "m68k": {("m68k", 32, "big")},
            "sparc64": {("sparc64", 64, "big")},
            "riscv32": {("riscv", 32, "little")},
            "riscv64": {("riscv", 64, "little")},
            "loongarch64": {("loongarch", 64, "little")},
        }
        if "native-elf" in by_engine:
            row = by_engine["native-elf"]
            return suggest("native-elf", "cpu-header-hint", "native-loader-reviewed" if row.get("native_ready") else "native-loader-review",
                           "호스트와 일치하는 ELF입니다. 실행 권한·로더를 확인하세요. 라이브러리와 실제 호환성은 미검증입니다.")
        if host not in native:
            return no_suggestion("host-unknown", "호스트 CPU 조건을 판단할 수 없습니다. 엔진을 직접 확인하세요.")
        guest = (evidence["architecture"], evidence["elf_class"], evidence["elf_byte_order"])
        if guest in native[host]:
            return no_suggestion("native-family", "같거나 호환 가능한 CPU 계열입니다. 먼저 Linux 기본 실행 조건을 확인하세요.")
        qemu = next((row for row in candidates if row["engine"] in QEMU_ELF), None)
        # QEMU has an exact machine/class/order match. Prefer it as a
        # conservative review path, not as a speed/compatibility ranking.
        if qemu and qemu["status"] == "command-found":
            return suggest(qemu["engine"], "cpu-header-hint", "cpu-match",
                           "CPU 헤더와 일치하는 QEMU 경로입니다. 게스트 ABI·sysroot를 확인하세요.")
        # FEX and Box64 are not universally applicable to every host CPU.
        specialized = [row for row in candidates if host == "aarch64"
                       and row["engine"] in ("fex", "box64") and row["status"] == "command-found"]
        if len(specialized) == 1:
            return suggest(specialized[0]["engine"], "cpu-header-hint", "cpu-match",
                           "ARM64 호스트의 CPU 변환 후보입니다. 게스트 라이브러리와 실제 엔진 지원을 확인하세요.")
        if len(specialized) > 1:
            return no_suggestion("multiple-cpu-routes", "여러 CPU 변환 후보가 있습니다. 준비된 게스트 환경을 직접 선택하세요.")
        if qemu:
            return suggest(qemu["engine"], "cpu-header-hint", "cpu-match",
                           "CPU 헤더와 일치하는 QEMU 경로입니다. 게스트 ABI·sysroot를 확인하세요.")
        return no_suggestion("no-cpu-route", "현재 CPU 헤더에 대응하는 추천 경로가 없습니다.")

    # Only plain script extensions and generic ZIP packages receive a weak
    # hint. Invalid or unclassified structured executables are not endorsed.
    script_engines = {"python", "node", "ruby", "perl", "lua", "php", "tcl", "r"}
    if kind == "unknown" and len(candidates) == 1 and candidates[0]["engine"] in script_engines:
        return suggest(candidates[0]["engine"], "extension-hint", "extension-only",
                       "스크립트 확장자만 일치합니다. 파일 내용과 언어 버전·의존성을 직접 확인하세요.")
    if kind == "zip" and len(candidates) == 1 and candidates[0]["engine"] in ("java", "love"):
        return suggest(candidates[0]["engine"], "extension-hint", "archive-extension",
                       "ZIP 헤더와 패키지 확장자 힌트입니다. 실행 가능한 패키지인지 직접 확인하세요.")
    return no_suggestion("insufficient-evidence", "신뢰할 만한 단일 추천 경로를 정할 수 없습니다. 후보를 직접 확인하세요.")


def routes(target, lookup=shutil.which):
    """Read-only routing hints; never choose a fallback or invoke an engine."""
    from .inspect import inspect_file

    path = checked_file(target, None)
    suffix = path.suffix.lower()
    evidence = inspect_file(str(path))
    automatic = SUFFIXES.get(suffix)
    engines = [automatic] if automatic else []
    for engine, (suffixes, _) in FILE_RUNTIME_ARGS.items():
        if suffix in suffixes and engine not in engines:
            engines.append(engine)
    for engine in CPU_ELF:
        if matching_cpu(engine, evidence):
            engines.append(engine)
    native_ready = False
    if evidence["format"] == "elf":
        from .elf_launch import executable_elf, native_match, native_identities
        try:
            detail = executable_elf(path)
            if native_match(detail, evidence["host_architecture"]):
                engines.insert(0, "native-elf")
                try:
                    native_identities(path, host=evidence["host_architecture"])
                    native_ready = True
                except CompatError:
                    pass
        except CompatError:
            pass
    candidates = []
    for engine in engines:
        spec = RUNTIMES[engine]
        candidates.append({
            "engine": engine,
            "operation": "install" if engine == "apk" or (engine == "wine" and suffix == ".msi") else "launch",
            "status": command_status(spec.command, lookup) if spec.command else "file-required",
            "requires_prefix": engine == "wine",
            **({"supports_sysroot": True} if engine in QEMU_ELF else {}),
            **({"native_ready": native_ready} if engine == "native-elf" else {}),
        })
    return {"auto_engine": automatic, "inspection": evidence, "candidates": candidates,
            "recommendation": route_guidance(path, evidence, candidates),
            "verification": "hints-only",
            "warning": "확장자·헤더·명령 존재 여부만 참고하세요. 호환성은 미검증이며 다른 엔진으로 자동 재실행하지 않습니다."}


def make_plan(engine, target, prefix=None, lookup=shutil.which, *, sysroot=None, python_venv=None):
    """Plan an explicit target; never download, initialize, install, or spawn."""
    if sys.platform != "linux":
        raise CompatError("이 실행 계층은 Linux 호스트용입니다.")
    if not isinstance(engine, str) or not isinstance(target, str) or len(target) > 4096 or "\0" in target:
        raise CompatError("실행 엔진과 대상을 확인해 주세요.")
    if engine == "auto":
        # Extension is a routing hint, not validation or a trust decision.
        engine = SUFFIXES.get(Path(target).suffix.lower(), "")
    if engine not in RUNTIMES:
        raise CompatError("지원하는 파일 확장자 또는 실행 엔진을 선택해 주세요.")
    if prefix is not None and engine != "wine":
        raise CompatError("Wine 이외의 엔진에는 prefix를 지정할 수 없습니다.")
    if sysroot is not None and engine not in QEMU_ELF:
        raise CompatError("QEMU user-mode에만 게스트 sysroot를 지정할 수 있습니다.")
    if python_venv is not None:
        if engine != "python":
            raise CompatError("Python 가상환경은 Python 엔진에만 지정할 수 있습니다.")
        from .launch_profile import venv_evidence
        path = checked_file(target, FILE_RUNTIME_ARGS["python"][0])
        root, rows = venv_evidence(python_venv)
        plan = Plan(engine, "launch", (str(Path(root) / "bin/python"), "-E", "-s", str(path)),
                    identities=rows + ((str(path), False, optional_fingerprint(path)),), python_venv=root)
        validate_plan_identity(plan)
        return plan
    if engine == "native-elf":
        from .elf_launch import native_identities
        path = checked_file(target, None)
        plan = Plan(engine, "launch", (str(path),), identities=native_identities(path))
        validate_plan_identity(plan)
        return plan
    if engine == "wine":
        path = checked_file(target, {".exe", ".msi"})
        env = (("WINEPREFIX", checked_prefix(prefix)),)
        from .prefixes import managed_binding
        binding = managed_binding(env[0][1])
        binary = binding.binary("wine") if binding else command("wine", lookup)
        argv = (binary, "msiexec", "/i", str(path)) if path.suffix.lower() == ".msi" else (binary, str(path))
        plan = guarded_plan(engine, "install" if path.suffix.lower() == ".msi" else "launch", argv, env, target=path, prefix=env[0][1])
        return binding.decorate(plan) if binding else plan
    if engine == "apk":
        path = checked_file(target, {".apk"})
        return guarded_plan(engine, "install", (command("waydroid", lookup), "app", "install", str(path)), target=path)
    if engine == "appimage":
        path = checked_file(target, {".appimage"})
        evidence = checked_appimage(path)
        plan = Plan(engine, "launch", (str(path),), identities=((str(path), False, evidence),))
        validate_plan_identity(plan)
        return plan
    if engine in FILE_RUNTIME_ARGS:
        suffixes, options = FILE_RUNTIME_ARGS[engine]
        path = checked_file(target, suffixes)
        # DOSBox interprets paths inside its guest command language. Do not
        # permit quote/control-character paths to become guest commands.
        if engine == "dosbox" and any(ch == '"' or ord(ch) < 32 or ord(ch) == 127 for ch in str(path)):
            raise CompatError("DOSBox에는 따옴표나 제어 문자가 없는 파일 경로를 선택해 주세요.")
        return guarded_plan(engine, "launch",
                            (command(RUNTIMES[engine].command, lookup), *options, str(path)), target=path)
    if engine in CPU_ELF:
        from .inspect import inspect_file

        path = checked_file(target, None)
        before = optional_fingerprint(path)
        evidence = inspect_file(str(path))
        if not matching_cpu(engine, evidence):
            raise CompatError("선택한 CPU 변환 엔진과 ELF 헤더 형식이 일치하지 않습니다.")
        binary = command(RUNTIMES[engine].command, lookup)
        if sysroot is None:
            plan = guarded_plan(engine, "launch", (binary, str(path)), target=path)
        else:
            from .elf_launch import sysroot_identities
            root, captured = sysroot_identities(path, sysroot)
            plan = Plan(engine, "launch", (binary, "-L", root, str(path)),
                        (("QEMU_LD_PREFIX", root),),
                        ((binary, False, optional_fingerprint(binary)),) + captured)
            validate_plan_identity(plan)
        if before is None or not any(p == str(path) and not directory and fp == before
                                     for p, directory, fp in plan.identities):
            raise CompatError("검사 중 파일이 바뀌었습니다. 다시 선택해 주세요.")
        return plan
    if engine in SCOPED_ENGINES:
        environment_name, program = scoped_target(engine, target)
        binary = command(RUNTIMES[engine].command, lookup)
        if engine == "distrobox":
            argv = (binary, "enter", "--name", environment_name, "--no-tty", "--", program)
        else:
            prefix_args = ("run", "--command=bottles-cli", "com.usebottles.bottles") if engine == "bottles-flatpak" else ()
            argv = (binary, *prefix_args, "run", "-b", environment_name, "-p", program)
        return guarded_plan(engine, "launch", argv)
    if engine == "scummvm":
        return guarded_plan(engine, "launch",
                            (command("scummvm", lookup), valid_id(SCUMMVM, target)))
    if engine == "android":
        return guarded_plan(engine, "launch", (command("waydroid", lookup), "app", "launch", valid_id(PACKAGE, target)))
    if engine == "flatpak":
        return guarded_plan(engine, "launch", (command("flatpak", lookup), "run", valid_id(FLATPAK, target)))
    if engine in ("flatpak-user", "flatpak-system"):
        ref = valid_flatpak_ref(target)
        scope = "--user" if engine == "flatpak-user" else "--system"
        return guarded_plan(engine, "launch", (command("flatpak", lookup), "run", scope, ref))
    if engine == "snap":
        return guarded_plan(engine, "launch", (command("snap", lookup), "run", valid_id(SNAP, target)))
    if engine == "steam":
        app_id = valid_id(STEAM, target)
        if int(app_id) > 4294967295:
            raise CompatError("Steam 앱 ID 범위를 확인해 주세요.")
        return guarded_plan(engine, "launch", (command("steam", lookup), "-applaunch", app_id))
    raise CompatError("지원하지 않는 실행 엔진입니다.")


def execute(plan):
    """Explicit foreground execution under the user's account, never sudo."""
    if os.geteuid() == 0:
        raise CompatError("관리자(root) 계정에서는 앱을 실행하지 않습니다.")
    # Import lazily: the managed-prefix module also uses the core planner.
    guard = nullcontext()
    if plan.engine == "wine":
        from .prefixes import managed_launch_guard, wine_environment
        guard = managed_launch_guard(dict(plan.environment).get("WINEPREFIX"), plan.wine_engine_dir)
    with guard as managed:
        validate_plan_identity(plan)
        env = wine_environment(dict(plan.environment)['WINEPREFIX'], plan.wine_engine_dir) if managed else os.environ.copy()
        env.update(dict(plan.environment))
        try:
            result = subprocess.run(plan.argv + plan.arguments, env=env, shell=False, check=False,
                                    **({"cwd": plan.cwd} if plan.cwd is not None else {}))
        except OSError as exc:
            raise CompatError("실행 파일을 시작하지 못했습니다. 설치 상태와 권한을 확인해 주세요.") from exc
        # A return code describes the invocation, not a usable window or app.
        return result.returncode
