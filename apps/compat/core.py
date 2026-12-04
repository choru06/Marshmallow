# SPDX-License-Identifier: MIT
"""Explicit, side-effect-free launch planning for optional installed runtimes.

A plan is not an app compatibility result or a security sandbox.
"""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys


class CompatError(ValueError):
    """A user-actionable planning error."""


@dataclass(frozen=True)
class Runtime:
    command: str
    description: str


RUNTIMES = {
    "wine": Runtime("wine", "Windows EXE/MSI; selected Wine prefix"),
    "android": Runtime("waydroid", "Installed Android package"),
    "apk": Runtime("waydroid", "Explicit APK installation"),
    "flatpak": Runtime("flatpak", "Installed Flatpak application"),
    "snap": Runtime("snap", "Installed Snap application"),
    "steam": Runtime("steam", "Steam app; Steam selects native/Proton"),
    "appimage": Runtime("", "Executable local AppImage"),
}
OPTIONAL = {
    "bottles": "bottles",
    "gamescope": "gamescope",
    "distrobox": "distrobox",
    "qemu": "qemu-system-x86_64",
    "rdp": "sdl-freerdp3",
    "box64": "box64",
    "fex": "FEXInterpreter",
}
SUFFIXES = {".exe": "wine", ".msi": "wine", ".apk": "apk",
            ".appimage": "appimage"}
PACKAGE = re.compile(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+")
FLATPAK = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*\.[A-Za-z_][A-Za-z0-9_-]*")
SNAP = re.compile(r"[a-z0-9][a-z0-9-]*(?:\.[a-z0-9][a-z0-9-]*)?")
STEAM = re.compile(r"[1-9][0-9]{0,9}")


@dataclass(frozen=True)
class Plan:
    engine: str
    operation: str
    argv: tuple
    environment: tuple = ()

    def public(self):
        return {"engine": self.engine, "operation": self.operation,
                "argv": list(self.argv), "environment": dict(self.environment),
                "verification": "not-tested",
                "warning": "실행 요청은 앱 호환성 또는 보안 격리를 보장하지 않습니다."}


def command(name, lookup):
    value = lookup(name)
    if not isinstance(value, str) or not os.path.isabs(value):
        raise CompatError(f"{name} 실행 파일을 찾지 못했습니다. 신뢰하는 배포판 패키지로 설치해 주세요.")
    return value


def probe(lookup=shutil.which):
    """Check PATH only; never start a session, service, or installer."""
    def status(name):
        value = lookup(name)
        return "command-found" if isinstance(value, str) and os.path.isabs(value) else "command-missing"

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
    if not stat.S_ISREG(info.st_mode) or path.suffix.lower() not in suffixes:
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
    # O_NONBLOCK prevents a replaced FIFO from blocking preflight. No chmod,
    # extraction, mount, or execution is performed by this check.
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise CompatError("일반 AppImage 파일이 필요합니다.")
            header = stream.read(12)
    except OSError as exc:
        raise CompatError("AppImage 헤더를 읽을 수 없습니다.") from exc
    if header[:4] != b"\x7fELF" or header[8:11] not in (b"AI\x01", b"AI\x02"):
        raise CompatError("AppImage 헤더를 확인하지 못했습니다.")
    if not os.access(path, os.X_OK):
        raise CompatError("AppImage 실행 권한이 없습니다. 신뢰하는 파일인지 확인 후 직접 부여해 주세요.")


def valid_id(pattern, target):
    if not isinstance(target, str) or not 0 < len(target) <= 255 or not pattern.fullmatch(target):
        raise CompatError("지원되는 앱 ID 형식을 확인해 주세요.")
    return target


def make_plan(engine, target, prefix=None, lookup=shutil.which):
    """Plan an explicit target; never download, initialize, install, or spawn."""
    if sys.platform != "linux":
        raise CompatError("이 실행 계층은 Linux 호스트용입니다.")
    if not isinstance(engine, str) or not isinstance(target, str):
        raise CompatError("실행 엔진과 대상을 확인해 주세요.")
    if engine == "auto":
        # Extension is a routing hint, not validation or a trust decision.
        engine = SUFFIXES.get(Path(target).suffix.lower(), "")
    if engine not in RUNTIMES:
        raise CompatError("지원하는 파일 확장자 또는 실행 엔진을 선택해 주세요.")
    if prefix is not None and engine != "wine":
        raise CompatError("Wine 이외의 엔진에는 prefix를 지정할 수 없습니다.")
    if engine == "wine":
        path = checked_file(target, {".exe", ".msi"})
        env = (("WINEPREFIX", checked_prefix(prefix)),)
        binary = command("wine", lookup)
        argv = (binary, "msiexec", "/i", str(path)) if path.suffix.lower() == ".msi" else (binary, str(path))
        return Plan(engine, "install" if path.suffix.lower() == ".msi" else "launch", argv, env)
    if engine == "apk":
        path = checked_file(target, {".apk"})
        return Plan(engine, "install", (command("waydroid", lookup), "app", "install", str(path)))
    if engine == "appimage":
        path = checked_file(target, {".appimage"})
        checked_appimage(path)
        return Plan(engine, "launch", (str(path),))
    if engine == "android":
        return Plan(engine, "launch", (command("waydroid", lookup), "app", "launch", valid_id(PACKAGE, target)))
    if engine == "flatpak":
        return Plan(engine, "launch", (command("flatpak", lookup), "run", valid_id(FLATPAK, target)))
    if engine == "snap":
        return Plan(engine, "launch", (command("snap", lookup), "run", valid_id(SNAP, target)))
    if engine == "steam":
        app_id = valid_id(STEAM, target)
        if int(app_id) > 4294967295:
            raise CompatError("Steam 앱 ID 범위를 확인해 주세요.")
        return Plan(engine, "launch", (command("steam", lookup), "-applaunch", app_id))
    raise CompatError("지원하지 않는 실행 엔진입니다.")


def execute(plan):
    """Explicit foreground execution under the user's account, never sudo."""
    if os.geteuid() == 0:
        raise CompatError("관리자(root) 계정에서는 앱을 실행하지 않습니다.")
    env = os.environ.copy()
    env.update(dict(plan.environment))
    try:
        result = subprocess.run(plan.argv, env=env, shell=False, check=False)
    except OSError as exc:
        raise CompatError("실행 파일을 시작하지 못했습니다. 설치 상태와 권한을 확인해 주세요.") from exc
    # A return code describes the invocation, not a usable window or app.
    return result.returncode
