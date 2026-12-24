#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Marshmallow 독립 세션을 현재 사용자 계정에 설치하거나 시험합니다."""
import argparse
import configparser
import hashlib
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
import time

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
                print("Super+C로 제어 센터에서 소리와 네트워크를 확인하세요. Super+Shift+E는 로그아웃 확인, Esc는 취소입니다.")
                print("셸이 응답하지 않을 때만 Super+Ctrl+Alt+Escape로 비상 종료하세요. 저장하지 않은 작업을 잃을 수 있습니다.")
            else:
                print("단축키와 입력기 자동 시작은 기존 compositor.toml 설정을 확인하세요.")
                print("기본 단축키를 쓰면 Super+Shift+E는 이제 즉시 종료가 아니라 로그아웃 확인입니다.")
                print("셸이 응답하지 않을 때만 Super+Ctrl+Alt+Escape로 비상 종료하세요. 저장하지 않은 작업을 잃을 수 있습니다.")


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
    from apps.native.menu_report import missing_dependencies

    for (_, package), names in missing_dependencies(ROOT).items():
        print(f"[선택 누락] {package} · {', '.join(names)} 실행에 필요합니다.")


def report_apps():
    from apps.native import menu_report

    applications = ts.xdg_home("XDG_DATA_HOME", ".local/share") / "applications"
    off = menu_report.menu_disabled(INSTALLED.parent / ts.RECEIPT)
    for line in menu_report.report(ROOT, INSTALLED.resolve(), sys.executable, applications.resolve(), menu_off=off):
        print(line)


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


def manage(action, binaries=None, apps=None):
    # Keep the receipt and transactions separate from a user's existing
    # standalone shell on Hyprland, KWin, etc. Never stop running sessions.
    source = INSTALLED if action == "status" and (INSTALLED / "touch_session.py").is_file() else ROOT
    command = [sys.executable, "-B", source / "touch_session.py", action,
               "--standalone", "--data-home", DATA]
    if action != "status":
        command.append("--apply")
    if binaries:
        command.extend(["--session-bin-dir", binaries])
    if apps is not None:
        command.append("--menu" if apps else "--no-menu")
    subprocess.run(command, check=True)


def tool(source, action, *extra):
    return [sys.executable, "-B", str(source / "touch_session.py"), action,
            "--standalone", "--data-home", str(DATA), *extra]


def run_json(command):
    # The recovery commands print one JSON line; their errors go to stderr.
    result = subprocess.run(command, stdout=subprocess.PIPE, text=True)
    if result.returncode:
        raise subprocess.CalledProcessError(result.returncode, command, result.stdout)
    lines = result.stdout.strip().splitlines()
    try:
        value = json.loads(lines[-1]) if lines else None
    except ValueError:
        value = None
    if not isinstance(value, dict):
        raise ValueError("복구 도구의 결과를 읽을 수 없습니다.")
    return value


def checkpoint_path():
    return INSTALLED.with_name("." + INSTALLED.name + ".rollback-checkpoint")


SKIP_CHECKPOINT = "복원 지점 없이 업데이트하려면 update --no-checkpoint를 사용하세요."


def checkpoint_before_update():
    """Keep the installed bundle that the update is about to replace."""
    status = run_json(tool(ROOT, "recovery-status"))
    if status.get("journal") in ("interrupted", "cleanup"):
        # update --apply would recover it first anyway; do it before the checkpoint.
        print("중단된 작업을 먼저 복구합니다.")
        manage("recover")
        status = run_json(tool(ROOT, "recovery-status"))
    if status.get("journal") != "none":
        raise ValueError("중단 작업 기록을 확인할 수 없어 업데이트하지 않았습니다. "
                         "python3 -B laptop.py recover의 안내를 먼저 확인하세요.")
    installation, saved = status.get("installation"), status.get("checkpoint")
    if installation == "absent":
        print("이전 설치본이 없어 업데이트 전 복원 지점을 만들지 않습니다.")
        return
    if installation != "verified":
        raise ValueError("현재 설치본이 설치 기록과 달라 업데이트 전 복원 지점을 만들 수 없어 업데이트하지 않았습니다. "
                         "python3 -B laptop.py status로 바뀐 파일을 확인하세요. " + SKIP_CHECKPOINT)
    if saved == "invalid":
        raise ValueError(f"기존 복원 지점을 검증할 수 없어 교체하지 않고 업데이트를 멈췄습니다. {checkpoint_path()}\n"
                         "이 폴더를 다른 위치에 보관한 뒤 다시 실행하세요. " + SKIP_CHECKPOINT)
    if saved == "identical":
        print("복원 지점이 현재 설치본과 같아 그대로 둡니다.", checkpoint_path())
    else:
        try:
            run_json(tool(ROOT, "checkpoint", "--apply", "--replace-checkpoint"))
        except subprocess.CalledProcessError:
            raise ValueError("업데이트 전 복원 지점을 만들지 못해 업데이트하지 않았습니다. "
                             "설치본은 바꾸지 않았습니다. " + SKIP_CHECKPOINT) from None
        print("업데이트 전 설치본을 복원 지점에 보관했습니다.", checkpoint_path())
    settings_snapshot()


def settings_snapshot():
    """Best effort: the existing offline snapshot tool keeps a copy of the shell settings."""
    if not (ts.xdg_home("XDG_CONFIG_HOME", ".config") / "marshmallow-touch.json").is_file():
        return
    script = ROOT / "companion-shell/standalone/settings_snapshots.py"
    result = subprocess.run([sys.executable, "-B", str(script), "create"],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        name = json.loads(result.stdout)["id"] if result.returncode == 0 else None
    except (ValueError, KeyError, TypeError):
        name = None
    if not isinstance(name, str):
        print("[확인 필요] 셸 설정 스냅샷을 만들지 못했습니다. 업데이트는 계속합니다.",
              (result.stderr.strip().splitlines() or [""])[-1])
        return
    print("셸 설정 스냅샷", name)
    snapshots = str(INSTALLED / "companion-shell/standalone/settings_snapshots.py")
    print("셸 설정을 되돌리려면 마시멜로를 닫고 미리보기 후 restore로 적용하세요. "
          + shlex.join(["python3", "-B", snapshots, "preview", name, "appearance", "accessibility", "graphics"]))


def describe_rollback(details):
    try:
        current = json.loads((INSTALLED.parent / ts.RECEIPT).read_bytes())["units"]["bundle"]
        manifest = checkpoint_path() / "manifest.json"
        saved = json.loads(manifest.read_bytes())["bundle"]
        stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(manifest.stat().st_mtime))
        changes = ts.format_changes(current, saved, details)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        print("변경 내역을 표시할 수 없습니다.")
        return
    print("복원 지점", checkpoint_path(), "(보관 시각", stamp + ")")
    print("현재 설치본을 복원 지점의 이전 설치본으로 되돌리면")
    print(changes)


def rollback(token=None, details=False):
    """Preview, or with the preview's token restore, the checkpointed bundle from a console."""
    status = run_json(tool(ROOT, "recovery-status"))
    if status.get("journal") != "none":
        raise ValueError("중단된 작업이 있습니다. 먼저 python3 -B laptop.py recover를 실행하세요.")
    if status.get("checkpoint") == "absent":
        raise ValueError("업데이트 전 복원 지점이 없습니다. laptop.py update가 업데이트 직전에 만듭니다.")
    if status.get("checkpoint") == "identical":
        print("현재 설치본이 복원 지점과 같습니다. 되돌릴 내용이 없습니다.")
        return
    if status.get("installation") != "verified" or status.get("checkpoint") != "verified":
        raise ValueError("현재 설치본이나 복원 지점을 검증할 수 없어 되돌리지 않습니다. "
                         "python3 -B laptop.py status로 바뀐 파일을 확인하세요. "
                         "복원 지점: " + str(checkpoint_path()))
    source = ROOT
    if ROOT == INSTALLED.resolve():
        # touch_session refuses to replace the bundle it runs from. The
        # checkpoint keeps its own verified copy of the previous tools.
        source = checkpoint_path() / "bundle"
        if not (source / "touch_session.py").is_file():
            raise ValueError("복원 지점에 복구 도구가 없습니다. 받은 배포 폴더에서 python3 -B laptop.py rollback을 실행하세요.")
        print("설치된 번들은 자기 자신을 되돌릴 수 없어 복원 지점에 보관된 이전 복구 도구로 실행합니다.")
    extra = ["--apply", "--rollback-token", token] if token is not None else []
    try:
        result = run_json(tool(source, "rollback", *extra))
    except subprocess.CalledProcessError:
        raise ValueError("이전 설치본으로 되돌리지 않았습니다. 위의 안내를 확인하세요. "
                         "설치된 폴더에서 실패했다면 받은 배포 폴더에서 python3 -B laptop.py rollback을 실행하세요.") from None
    state = result.get("state")
    if state == "unchanged":
        print("현재 설치본이 복원 지점과 같습니다. 되돌릴 내용이 없습니다.")
    elif state == "ready" and token is None and isinstance(result.get("token"), str):
        describe_rollback(details)
        print("확인 토큰", result["token"])
        print("미리보기입니다. 아무것도 바꾸지 않았습니다. 마시멜로 셸과 앱을 모두 닫고 아래 명령으로 적용하세요.")
        print(shlex.join(["python3", "-B", str(ROOT / "laptop.py"), "rollback",
                          "--rollback-token", result["token"], "--apply"]))
    elif state == "restored" and token is not None:
        print("업데이트 전 설치본으로 되돌렸습니다. 복원 지점은 그대로 남겨 둡니다.")
        print("compositor.toml, 셸 설정과 앱 메뉴 등록은 바꾸지 않았습니다.")
        print("셸 설정도 되돌리려면 "
              + shlex.join(["python3", "-B", str(INSTALLED / "companion-shell/standalone/settings_snapshots.py"), "list"])
              + "로 업데이트 전 스냅샷을 확인하세요.")
        print("안전 모드 기록을 지우려면 "
              + shlex.join(["sh", str(INSTALLED / SESSION), "--reset-recovery"]) + "를 실행하세요.")
        print("다시 업데이트하려면 받은 배포 폴더에서 python3 -B laptop.py update를 실행하세요.")
    else:
        raise ValueError("복구 도구의 결과를 확인할 수 없습니다.")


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
        if name == "update":
            sub.add_argument("--no-checkpoint", action="store_true",
                             help="업데이트 전 설치본 복원 지점과 셸 설정 스냅샷을 만들지 않음")
        if name != "check":
            menu = sub.add_mutually_exclusive_group()
            menu.add_argument("--no-apps", dest="apps", action="store_false", default=None,
                              help="내장 앱을 앱 메뉴에 등록하지 않음 (설치 기록에 저장, update는 등록한 항목 제거)")
            menu.add_argument("--apps", dest="apps", action="store_true", default=None, help="--no-apps로 끈 앱 메뉴 등록을 다시 켬")
    for name in ("smoke", "nested", "native", "safe", "status", "remove", "recover"):
        actions.add_parser(name)
    restore = actions.add_parser("rollback", allow_abbrev=False,
                                 help="업데이트 전 복원 지점의 설치본으로 되돌리기 (기본은 미리보기)")
    restore.add_argument("--details", action="store_true", help="미리보기에서 바뀌는 경로 표시")
    restore.add_argument("--rollback-token", help="미리보기에서 받은 확인 토큰")
    restore.add_argument("--apply", action="store_true", help="미리보기 토큰과 함께 실제로 되돌리기")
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
    if action == "rollback":
        if args.apply != (args.rollback_token is not None):
            restore.error("--apply와 미리보기의 --rollback-token을 함께 사용하세요.")
        if args.apply and args.details:
            restore.error("--details는 미리보기에서 사용하세요.")
        rollback(args.rollback_token, args.details)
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
        if action == "update":
            if args.no_checkpoint:
                print("--no-checkpoint: 업데이트 전 복원 지점과 셸 설정 스냅샷을 만들지 않습니다.")
            else:
                checkpoint_before_update()
        manage(action, binaries, args.apps)
    defaults(config)
    report_apps()
    print("중첩 실행", shlex.join(["python3", str(INSTALLED / "laptop.py"), "nested"]))
    print("기본 로그인 세션은 변경하지 않았습니다. 로그인 메뉴에 등록했다면 Marshmallow (Laptop Beta)를 선택하세요.")
    print("기존 데스크톱으로 돌아가려면 로그아웃 후 로그인 메뉴에서 원래 세션을 선택하세요.")
    if action == "update" and checkpoint_path().is_dir():
        print("업데이트 뒤 시작하지 못하면 TTY에서 아래 명령으로 업데이트 전 설치본을 미리 보고 되돌릴 수 있습니다.")
        print(shlex.join(["python3", "-B", str(INSTALLED / "laptop.py"), "rollback"]))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"중단했습니다. {error}")
