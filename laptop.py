#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Marshmallow 독립 세션을 현재 사용자 계정에 설치하거나 시험합니다."""
import argparse
import configparser
import hashlib
from importlib.util import find_spec
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import socket
import struct
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent
if sys.platform != "linux" or sys.version_info < (3, 9):
    sys.exit("Linux와 Python 3.9 이상이 필요합니다.")

import touch_session as ts
sys.path.insert(0, str(ROOT / "companion-shell/standalone"))
import install_compositor as ic
from session_profile import SHORTCUTS

PROGRAMS = ("marshmallow-compositor", "marshmallow-daemon")
DATA = Path.home() / ".local/share/marshmallow-laptop"
INSTALLED = DATA / ts.STANDALONE_PRODUCT / ts.VERSION
SESSION = Path("companion-shell/standalone/marshmallow-session.sh")


def verify_prebuilt(directory):
    if platform.machine() not in ("x86_64", "amd64"):
        raise ValueError("이 CPU에서는 install --build로 직접 빌드하세요.")
    if not (directory / "SHA256SUMS").is_file():
        raise ValueError("사전 빌드가 없습니다. install --build를 사용하세요.")
    records = (directory / "SHA256SUMS").read_text(encoding="ascii").splitlines()
    for name in PROGRAMS:
        path = directory / name
        if not path.is_file() or path.is_symlink() or not os.access(path, os.X_OK):
            raise ValueError(f"실행 파일 또는 실행 권한을 확인하세요. {path}")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if records.count(f"{digest}  {name}") != 1:
            raise ValueError(f"체크섬 불일치. 배포 파일을 다시 확인하세요. {name}")


def require_local_console():
    if (any(os.environ.get(key) for key in ("DISPLAY", "WAYLAND_DISPLAY", "SSH_CONNECTION", "SSH_TTY"))
            or not os.isatty(0) or not re.fullmatch(r"/dev/tty[0-9]+", os.ttyname(0))):
        raise ValueError("기존 그래픽 세션에서 로그아웃하고 로컬 TTY에 로그인한 뒤 실행하세요.")


def starter():
    # Only bind keys for commands that exist at first install.
    ipc = ["qs", "ipc", "--path", str(INSTALLED / "companion-shell/shell.qml"), "call", "marshmallow"]
    text = "super_tap_command = " + json.dumps([*ipc, "toggleApps"], ensure_ascii=False) + "\n"
    if shutil.which("fcitx5"):
        text += 'autostart = [["fcitx5", "-d"]]\n'
    text += ic.STARTER_CONFIG
    # Keep native Show Desktop, floating and workspace switching shortcuts.
    commands = {"Super+" + key: [*ipc, method] for key, _, method in SHORTCUTS if key not in ("D", "V")}
    for terminal in ("kitty", "konsole", "foot", "alacritty", "gnome-terminal", "x-terminal-emulator"):
        if shutil.which(terminal):
            commands["Super+Return"] = [terminal]
            break
    keys = {
        "wpctl": [("AudioRaiseVolume", "set-volume -l 1.0 @DEFAULT_AUDIO_SINK@ 5%+"),
                  ("AudioLowerVolume", "set-volume @DEFAULT_AUDIO_SINK@ 5%-"),
                  ("AudioMute", "set-mute @DEFAULT_AUDIO_SINK@ toggle"),
                  ("AudioMicMute", "set-mute @DEFAULT_AUDIO_SOURCE@ toggle")],
        "brightnessctl": [("MonBrightnessUp", "set 5%+"), ("MonBrightnessDown", "set 5%-")],
        "playerctl": [("AudioPlay", "play-pause"), ("AudioNext", "next"), ("AudioPrev", "previous")],
    }
    for program, bindings in keys.items():
        if shutil.which(program):
            for key, args in bindings:
                commands["XF86" + key] = [program, *args.split()]
    for chord, command in commands.items():
        text += f'\n[[binding]]\nkeys = "{chord}"\naction = "spawn"\ncommand = {json.dumps(command, ensure_ascii=False)}\n'
    return text.encode()


def defaults(config=None):
    for path, data in [(ic.config_dir() / "compositor.toml", config or starter()),
                       (ic.portal_config_dir() / ic.PORTALS_NAME, ic.PORTALS_CONFIG.encode())]:
        created = ic.publish_new_config(path, data)
        print("설정 생성" if created else "기존 설정 유지", path)
        if path.name == "compositor.toml":
            if created:
                print("Super+A로 앱 목록에서 ‘계산기’나 ‘설정’을 검색하세요. Super+E로 파일을 엽니다.")
                print("Super+C로 제어 센터에서 소리와 네트워크를 확인하세요. Super+Shift+E로 종료합니다.")
            else:
                print("단축키와 입력기 자동 시작은 기존 compositor.toml 설정을 확인하세요.")


def build(directory):
    for manifest, program, features in (
        ("compositor/Cargo.toml", PROGRAMS[0], ["--features", "native-session"]),
        ("companion-shell/standalone/rust/Cargo.toml", PROGRAMS[1], []),
    ):
        subprocess.run(["cargo", "build", "--release", "--locked", "--manifest-path", ROOT / manifest,
                        "--bin", program, "--target-dir", directory, *features], cwd=ROOT,
                       env={**os.environ, "CARGO_INCREMENTAL": "0"}, check=True)
    return directory / "release"


def connected_outputs(drm=Path("/sys/class/drm")):
    outputs = {}
    for path in sorted(drm.glob("card[0-9]*-*/status")):
        card, port = path.parent.name.split("-", 1)
        try:
            if path.read_text().strip() == "connected":
                outputs.setdefault(card, []).append(port)
        except OSError:
            continue
    return outputs


def check_hangul():
    roots = [ts.xdg_home("XDG_DATA_HOME", ".local/share")]
    shared = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    roots.extend(Path(path) for path in shared.split(os.pathsep) if os.path.isabs(path))
    if not any((root / "fcitx5/inputmethod/hangul.conf").is_file() for root in roots):
        print("[선택 누락] fcitx5-hangul 한글 엔진을 설치하고 Fcitx5 설정에서 한글 입력기를 추가하세요.")
        return
    profile = ts.xdg_home("XDG_CONFIG_HOME", ".config") / "fcitx5/profile"
    groups = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        if profile.is_file():
            with profile.open(encoding="utf-8") as stream:
                groups.read_file(stream)
    except (OSError, UnicodeError, configparser.Error):
        print("[확인 필요] Fcitx5 프로필을 읽을 수 없습니다. 설정에서 한글 입력기와 전환 키를 확인하세요.")
        return
    if any(re.fullmatch(r"Groups/\d+/Items/\d+", section) and groups[section].get("Name") == "hangul"
           for section in groups.sections()):
        print("[확인] Fcitx5 프로필에 한글 입력기 등록 확인. 로그인 후 한영 전환과 조합을 시험하세요.")
    else:
        print("[확인 필요] Fcitx5 설정에서 한글 입력기를 추가하고 한영 전환 키를 확인하세요.")


def check_app_modules():
    from apps.native.app_catalog import available_apps

    packages = {("PySide6.QtQuick", "PySide6"): ["내장 앱 공통"]}
    for app in available_apps(ROOT, menu=True):
        for dependency in app.optional:
            packages.setdefault(dependency, []).append(app.ko)
    for (module, package), names in packages.items():
        try:
            if find_spec(module) is not None:
                continue
        except (ImportError, OSError, ValueError):
            pass
        print(f"[선택 누락] {package} · {', '.join(names)} 실행에 필요합니다.")


def requirements(native, source):
    build_deps, runtime = ic.collect_report(native=native, runtime_only=not source)
    missing = [row for row in build_deps + runtime if row["required"] and not row["ok"]]
    for row in build_deps + runtime:
        if row["required"] or not row["ok"] or row["name"].startswith("/dev/dri"):
            label = "확인" if row["ok"] else ("필수 누락" if row["required"] else "선택 누락")
            print(f"[{label}] {row['name']} {row['detail']}")
    for command, purpose in (("swaylock", "화면 잠금"), ("swayidle", "유휴·절전 전 잠금 요청")):
        if not shutil.which(command):
            print(f"[선택 누락] {command} 일반 로그인에서 {purpose}에 필요합니다.")
    check_hangul()
    check_app_modules()
    if native:
        outputs = connected_outputs()
        for card, ports in outputs.items():
            print(f"[연결] {card}  {', '.join(ports)}")
        if len(outputs) > 1:
            print("여러 GPU에 화면이 연결되어 있습니다. 현재는 선택한 GPU의 화면만 한 세션에서 구동합니다.")
    if missing:
        for family, command in ic.install_hints(missing).items():
            print("CachyOS/Arch" if family == "arch" else family, command)
        raise ValueError("필수 항목을 확인하세요. 가상 화면에서 시험할 때는 --nested-only를 사용하세요.")


def environment(root, binaries):
    return {**os.environ, "MARSHMALLOW_STANDALONE": "1", "MARSHMALLOW_COMPOSITOR": "marshmallow",
            "MARSHMALLOW_COMPOSITOR_BIN": str(binaries / PROGRAMS[0]),
            "MARSHMALLOW_DAEMON": str(binaries / PROGRAMS[1]),
            "MARSHMALLOW_SHELL_DIR": str(root / "companion-shell"), "PYTHONDONTWRITEBYTECODE": "1"}


def validate(root, binaries, native, config):
    env = environment(root, binaries)
    compositor = binaries / PROGRAMS[0]
    try:
        subprocess.run([compositor, "--version"], check=True, timeout=10)
        with tempfile.TemporaryDirectory(prefix="mm-check-") as temp:
            candidate = Path(temp) / "compositor.toml"
            candidate.write_bytes(config)
            existing = ic.config_dir() / "compositor.toml"
            if os.path.lexists(existing):
                if not existing.is_file():
                    raise ValueError(f"설정 경로를 확인하세요. {existing}")
                candidate = existing
            subprocess.run([compositor, "--config", candidate, "--check-config"], check=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError(f"실행 파일과 설정을 확인하세요. 라이브러리가 맞지 않으면 install --build를 사용하세요. {error}") from error
    subprocess.run(["sh", root / "companion-shell/start.sh", "--check"], env=env, check=True, timeout=30)
    subprocess.run(["sh", root / SESSION, "--native" if native else "--nested", "--check"],
                   env=env, check=True, timeout=30)


def manage(action, binaries=None):
    # Keep the receipt and transactions separate from a user's existing
    # standalone shell on Hyprland, KWin, etc. Never stop running sessions.
    source = INSTALLED if action == "status" and (INSTALLED / "touch_session.py").is_file() else ROOT
    command = [sys.executable, "-B", source / "touch_session.py", action,
               "--standalone", "--data-home", DATA]
    if action != "status":
        command.append("--apply")
    if binaries:
        command.extend(["--session-bin-dir", binaries])
    subprocess.run(command, check=True)


def benchmark(duration):
    from source import benchmark_compositors as bench

    try:
        path = bench.compositor_socket()
        credentials = struct.Struct("iII")  # Linux struct ucred: pid, uid, gid
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(2.0)
            client.connect(str(path))
            pid, uid, _ = credentials.unpack(
                client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, credentials.size))
    except (OSError, ValueError) as error:
        raise ValueError("현재 Wayland 세션의 Marshmallow 컴포지터에 연결할 수 없습니다. "
                         f"Marshmallow 세션 안에서 실행하세요. {error}") from error

    installed = INSTALLED / "companion-shell/bin" / PROGRAMS[0]
    try:
        matches = (pid > 0 and uid == os.geteuid() and not installed.is_symlink()
                   and os.path.samefile(Path(f"/proc/{pid}/exe"), installed))
    except OSError as error:
        raise ValueError(f"실행 중인 컴포지터와 설치 파일을 확인할 수 없습니다. {error}") from error
    if not matches:
        raise ValueError("현재 세션이 이 계정에 설치된 Marshmallow 컴포지터와 일치하지 않습니다.")

    if bench.main(["--label", "marshmallow-laptop", "--pid", f"compositor={pid}",
                   "--duration", str(duration), "--compositor-stats", "--compositor-socket", str(path)]):
        raise ValueError("컴포지터 측정에 실패했습니다.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("check", "install", "update"):
        sub = actions.add_parser(name)
        sub.add_argument("--build", action="store_true", help="노트북에서 소스 빌드 (check에서는 의존성만 확인)")
        sub.add_argument("--nested-only", action="store_true", help="DRM·좌석 검사를 생략하고 창 안에서 시험")
    for name in ("smoke", "nested", "native", "safe", "status", "remove", "recover"):
        actions.add_parser(name)
    summary = ("현재 세션의 컴포지터 CPU·PSS·프레임 통계를 JSON으로 출력합니다. "
               "시작할 때 stats reset으로 누적 프레임 통계를 초기화합니다.")
    measure = actions.add_parser("benchmark", help=summary, description=summary, allow_abbrev=False)
    measure.add_argument("--duration", type=float, default=15, help="측정 시간(초), 1~300초, 기본 15초")
    about = ("문제를 알릴 때 공유할 진단 보고서를 만듭니다. 사용자 경로·이름, 창·앱 제목, 네트워크 이름, "
             "주소, 비밀값을 가리고 어디에도 업로드하지 않습니다.")
    report = actions.add_parser("report", help=about, description=about, allow_abbrev=False)
    report.add_argument("--output", type=Path, help="새 파일(권한 0600)로 저장. 기존 파일은 덮어쓰지 않음")
    args = parser.parse_args(argv)
    action = args.action
    if action != "check" and os.geteuid() == 0:
        raise ValueError("sudo 없이 일반 사용자 계정에서 실행하세요.")
    if action == "benchmark":
        if not 1 <= args.duration <= 300:
            measure.error("--duration은 1~300초 사이여야 합니다.")
        benchmark(args.duration)
        return
    if action == "report":
        import diagnostic_report
        options = ["--data-home", str(DATA)] + (["--output", str(args.output)] if args.output else [])
        if diagnostic_report.main(options):
            raise ValueError("보고서를 저장하지 못했습니다.")
        return
    if action in ("status", "remove", "recover"):
        manage(action)
        return
    if action in ("nested", "native", "safe"):
        native = action != "nested"
        if native:
            require_local_console()
        if not (INSTALLED / SESSION).is_file():
            raise ValueError("먼저 배포 폴더에서 python3 laptop.py install을 실행하세요.")
        env = environment(INSTALLED, INSTALLED / "companion-shell/bin")
        launch = ["sh", str(INSTALLED / SESSION), "--native" if native else "--nested"]
        subprocess.run([*launch, "--check"], env=env, check=True, timeout=30)
        if action == "safe":
            launch.append("--safe-mode")
        os.execvpe("sh", launch, env)

    installed = ROOT == INSTALLED.resolve()
    binaries = ROOT / "companion-shell/bin" if installed else ROOT / "prebuilt"
    if action == "smoke":
        if not installed:
            verify_prebuilt(binaries)
        subprocess.run([sys.executable, "-B", ROOT / "tests/shell_smoke.py",
                        "--require-runtime", "--marshmallow-headless"],
                       env=environment(ROOT, binaries), check=True)
        return
    if installed and (action != "check" or args.build):
        raise ValueError("소스 빌드와 설치·업데이트는 새 배포 폴더에서 실행하세요.")
    native = not args.nested_only
    requirements(native, args.build)
    if action == "check" and args.build:
        return
    if not args.build and not installed:
        verify_prebuilt(binaries)
    config = starter()
    with tempfile.TemporaryDirectory(prefix="mm-laptop-") as temp:
        if args.build:
            binaries = build(Path(temp))
        validate(ROOT, binaries, native, config)
        if action == "check":
            return
        manage(action, binaries)
    defaults(config)
    print("중첩 실행", shlex.join(["python3", str(INSTALLED / "laptop.py"), "nested"]))
    print("기본 로그인 세션은 변경하지 않았습니다. 로그인 메뉴에 등록했다면 Marshmallow (Laptop Beta)를 선택하세요.")
    print("기존 데스크톱으로 돌아가려면 로그아웃 후 로그인 메뉴에서 원래 세션을 선택하세요.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"중단했습니다. {error}")
