# SPDX-License-Identifier: MIT
"""Read-only runtime setup hints; no package resolution or privileged execution."""
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import stat

from .core import RUNTIMES, QEMU_ELF, command_status, probe
from .prefixes import valid_name

MAX_RELEASE_BYTES = 65536
UNKNOWN = {"id": "unknown", "version": "", "variant": ""}
FIELD = re.compile(r"[a-zA-Z0-9_.-]{1,80}")
FIELDS = {"ID": "id", "VERSION_ID": "version", "VARIANT_ID": "variant"}
MANAGERS = {"debian": "apt", "ubuntu": "apt", "fedora": "dnf", "arch": "pacman"}
# Only fixed package names for the supported exact distro IDs, not ID_LIKE.
# Availability, versions, repository configuration and architecture must still
# be verified by the user's package manager. Do not enable repositories.
PACKAGES = {
    "wine": ("wine", "wine", "wine"),
    "flatpak": ("flatpak", "flatpak", "flatpak"),
    "java": ("default-jre", "java-latest-openjdk", "jre-openjdk"),
    "python": ("python3", "python3", "python"),
    "node": ("nodejs", "nodejs", "nodejs"),
    "dosbox": ("dosbox", None, "dosbox"),
    "qemu-user": ("qemu-user", "qemu-user", "qemu-user"),
    "waydroid": (None, "waydroid", None),
}
ALIASES = {"android": "waydroid", "apk": "waydroid", "flatpak-user": "flatpak",
           "flatpak-system": "flatpak", **{key: "qemu-user" for key in QEMU_ELF}}
GUIDES = {
    "wine": ("https://www.winehq.org/", "기존 사용자 소유 Wine prefix가 필요합니다. 32비트 지원과 그래픽 드라이버를 확인하세요."),
    "waydroid": ("https://docs.waydro.id/usage/install-on-desktops", "커널·Wayland·Android 이미지 및 컨테이너/세션 준비가 필요합니다."),
    "flatpak": ("https://flatpak.org/setup/", "기존 사용자/시스템 설치 범위와 앱 ref를 확인하세요."),
    "snap": ("https://snapcraft.io/docs/installing-snapd", "snapd 서비스 및 기존 설치 앱이 필요합니다."),
    "steam": ("https://store.steampowered.com/about/", "Steam 로그인 및 앱 설치, 필요 시 Proton 설정이 필요합니다."),
    "appimage": ("https://docs.appimage.org/user-guide/run-appimages.html", "별도 런타임 명령이 아니라 신뢰하는 AppImage 파일, 실행 권한 및 호스트 FUSE 지원을 확인하세요."),
    "java": ("https://openjdk.org/", "프로그램이 요구하는 Java 버전 및 의존성을 확인하세요."),
    "dotnet": ("https://learn.microsoft.com/dotnet/core/install/linux", "프로그램에 맞는 .NET runtime 및 배포판별 지원 버전을 선택하세요."),
    "mono": ("https://www.mono-project.com/download/stable/", "Mono 호환 관리형 프로그램과 필요한 라이브러리를 확인하세요."),
    "python": ("https://www.python.org/downloads/", "프로그램이 요구하는 Python 버전 및 가상 환경/의존성을 준비하세요."),
    "node": ("https://nodejs.org/en/download", "프로그램이 요구하는 Node.js 버전 및 의존성을 확인하세요."),
    "ruby": ("https://www.ruby-lang.org/", "프로그램에 맞는 Ruby 버전과 gem 의존성을 준비하세요."),
    "perl": ("https://www.perl.org/", "Perl 버전과 프로그램이 요구하는 모듈을 준비하세요."),
    "lua": ("https://www.lua.org/", "프로그램에 맞는 Lua 버전과 모듈을 준비하세요."),
    "php": ("https://www.php.net/manual/en/features.commandline.php", "PHP CLI 및 필요한 확장을 준비하세요. 웹 서버는 시작하지 않습니다."),
    "tcl": ("https://www.tcl-lang.org/", "Tcl 버전과 필요한 패키지를 확인하세요. Tk 전용 앱은 별도 환경이 필요합니다."),
    "r": ("https://www.r-project.org/", "Rscript 및 필요한 R 패키지를 준비하세요."),
    "ruffle": ("https://ruffle.rs/", "데스크톱 Ruffle과 신뢰하는 로컬 SWF를 준비하세요. ActionScript 및 외부 리소스 호환은 앱별로 다릅니다."),
    "love": ("https://love2d.org/", "게임이 요구하는 LÖVE 버전과 .love 패키지를 준비하세요."),
    "wasmtime": ("https://docs.wasmtime.dev/cli.html", "독립 실행 가능한 WebAssembly/WASI 모듈과 맞는 Wasmtime 버전을 준비하세요. 브라우저 API나 호스트 디렉터리 매핑은 제공하지 않습니다."),
    "dosbox": ("https://www.dosbox.com/", "DOS 프로그램 및 별도 설정을 준비하세요."),
    "scummvm": ("https://www.scummvm.org/downloads/", "지원 게임 데이터 및 등록된 target을 준비하세요."),
    "box64": ("https://github.com/ptitSeb/box64", "지원 호스트 CPU와 게스트 라이브러리를 준비하세요. 명령 존재만으로 실행을 보장하지 않습니다."),
    "fex": ("https://github.com/FEX-Emu/FEX", "지원 ARM64 호스트 및 x86/x86-64 rootfs를 준비하세요."),
    "qemu-user": ("https://www.qemu.org/docs/master/user/main.html", "게스트 CPU 및 동적 바이너리의 sysroot/라이브러리를 확인하세요. 전체 OS 가상화는 별도입니다."),
    "bottles": ("https://docs.usebottles.com/getting-started/installation", "Bottles 및 사전 구성한 bottle/프로그램이 필요합니다."),
    "bottles-flatpak": ("https://docs.usebottles.com/getting-started/installation", "Flatpak 명령과 실제 Bottles 앱은 별개입니다. Bottles 앱 및 bottle/프로그램을 직접 확인하세요."),
    "distrobox": ("https://distrobox.it/", "Distrobox 및 rootless 컨테이너 관리자, 사전 구성한 컨테이너/프로그램을 준비하세요."),
}


def parse_os_release(text):
    if not isinstance(text, str) or len(text) > MAX_RELEASE_BYTES:
        return dict(UNKNOWN)
    result = dict(UNKNOWN)
    seen = set()
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if key not in FIELDS or not sep:
            continue
        if key in seen:
            return dict(UNKNOWN)
        seen.add(key)
        # os-release permits quoted strings; this limited subset deliberately
        # refuses escapes, expansions, shell syntax and compound values.
        if len(value) >= 2 and value[0] in ('"', "'") and value[-1] == value[0]:
            value = value[1:-1]
        if not value and key != "ID":
            continue
        if not FIELD.fullmatch(value):
            return dict(UNKNOWN)
        result[FIELDS[key]] = value.lower()
    return result


def read_os_release(primary=Path("/etc/os-release"), fallback=Path("/usr/lib/os-release")):
    for path in (primary, fallback):
        try:
            pinned = os.open(path, os.O_PATH | os.O_CLOEXEC)
        except FileNotFoundError:
            continue
        except OSError:
            return dict(UNKNOWN)
        try:
            if not stat.S_ISREG(os.fstat(pinned).st_mode):
                return dict(UNKNOWN)
            with open(f"/proc/self/fd/{pinned}", "rb") as stream:
                data = stream.read(MAX_RELEASE_BYTES + 1)
            if len(data) > MAX_RELEASE_BYTES:
                return dict(UNKNOWN)
            return parse_os_release(data.decode("utf-8"))
        except (OSError, UnicodeError):
            return dict(UNKNOWN)
        finally:
            os.close(pinned)
    return dict(UNKNOWN)


def setup_report(*, distro=None, machine=None, lookup=shutil.which, immutable=None):
    distro = read_os_release() if distro is None else distro
    machine = (machine or platform.machine()).lower()
    machine = {"amd64": "x86_64", "arm64": "aarch64"}.get(machine, machine)
    immutable = os.path.exists("/run/ostree-booted") if immutable is None else immutable
    distro_id = distro.get("id", "unknown")
    manager = MANAGERS.get(distro_id, "")
    variant = distro.get("variant", "")
    supported = (not immutable and machine == "x86_64" and bool(manager)
                 and (distro_id != "fedora" or variant in ("", "workstation", "server", "kde", "cloud"))
                 and command_status(manager, lookup) == "command-found"
                 and command_status("sudo", lookup) == "command-found")
    statuses = probe(lookup)["engines"]
    rows = []
    for engine, spec in RUNTIMES.items():
        group = ALIASES.get(engine, engine)
        doc, preparation = GUIDES[group]
        status = statuses[engine]["status"]
        install = []
        if supported and status == "command-missing" and group in PACKAGES:
            package = PACKAGES[group][{"apt": 0, "dnf": 1, "pacman": 2}[manager]]
            if package:
                install = ["sudo", manager, "-S" if manager == "pacman" else "install", package]
        rows.append({"engine": engine, "command": spec.command, "status": status,
                     "preparation": preparation, "documentation": doc,
                     "install_argv": install, "install_command": shlex.join(install) if install else ""})
    return {"distribution": dict(distro), "architecture": machine,
            "package_manager": manager, "package_guidance": "curated-hints" if supported else "manual-only",
            "engines": rows, "system_vm": {"command": "qemu-system-x86_64",
                "status": command_status("qemu-system-x86_64", lookup),
                "documentation": "https://www.qemu.org/docs/master/system/invocation.html",
                "preparation": "앱 센터 가상 머신에서 별도로 KVM API와 미디어를 확인하세요."},
            "verification": "presence-only",
            "warning": "명령 발견은 설치된 앱, 버전, 그래픽, 커널 또는 호환성 검증이 아닙니다. 설치 명령은 후보이며 저장소/버전을 확인한 후 직접 실행하세요."}


def prefix_commands(name):
    name = valid_name(name)
    base = ["python3", "-B", "-m", "apps.compat", "prefix"]
    return {"create": base + ["create", name], "plan": base + ["plan-init", name],
            "initialize": base + ["init", name]}
