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
import stat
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
LOCK_COMMANDS = (("swaylock", "화면 잠금"), ("swayidle", "유휴·절전 전 잠금 요청"))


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
    for command, purpose in LOCK_COMMANDS:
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


# The optional system login entry. session-entry only ever installs or removes
# these two files, in this order, and never changes the default session.
SYSTEM_ROOT = Path("/")
SESSION_ENTRY = (
    ("companion-shell/standalone/marshmallow-laptop-session", "/usr/local/bin/marshmallow-laptop-session", 0o755),
    ("companion-shell/standalone/marshmallow-laptop.desktop",
     "/usr/share/wayland-sessions/marshmallow-laptop.desktop", 0o644),
)
SESSION_DIRS = (("wayland", "/usr/share/wayland-sessions"), ("x11", "/usr/share/xsessions"))
# Unit name: (label, whether it lists /usr/share/wayland-sessions; None: depends on its greeter).
DISPLAY_MANAGERS = {
    "gdm": ("GDM", True), "gdm3": ("GDM", True), "sddm": ("SDDM", True), "lightdm": ("LightDM", True),
    "plasmalogin": ("Plasma Login Manager", True), "cosmic-greeter": ("COSMIC Greeter", True),
    "ly": ("Ly", True), "greetd": ("greetd", None), "lxdm": ("LXDM", False), "xdm": ("XDM", False),
}
ENTRY_STATES = {"absent": "없음", "same": "설치됨·같음", "mode": "설치됨·권한만 다름",
                "different": "설치됨·다름", "unexpected": "확인 필요"}
SYSTEM_TOOLS = "/usr/bin:/bin"


def system_path(path):
    return SYSTEM_ROOT / path.lstrip("/")


def read_limited(path, limit=65536):
    # Only regular files: a FIFO or device in a session folder must not block.
    if not path.is_file():
        raise OSError(f"일반 파일이 아닙니다. {path}")
    with path.open("rb") as stream:
        return stream.read(limit)


def desktop_fields(text):
    """Unlocalized keys of the [Desktop Entry] group, first value wins."""
    fields, inside = {}, False
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            inside = line == "[Desktop Entry]"
        elif inside and "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            fields.setdefault(key.strip(), value.strip())
    return fields


def entry_state(path, data, mode):
    try:
        info = os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return "absent", ""
    except OSError as error:
        return "unexpected", f"확인할 수 없음 {error}"
    if stat.S_ISLNK(info.st_mode):
        return "different", "심볼릭 링크입니다"
    if not stat.S_ISREG(info.st_mode):
        return "unexpected", "일반 파일이 아닙니다"
    try:
        current = read_limited(path, len(data) + 1)
    except OSError as error:
        return "unexpected", f"읽을 수 없음 {error}"
    if current != data:
        return "different", "배포본과 내용이 다릅니다 (직접 고쳤거나 이전 버전)"
    if stat.S_IMODE(info.st_mode) != mode:
        return "mode", f"권한 {stat.S_IMODE(info.st_mode):04o}, 필요한 권한 {mode:04o}"
    return "same", ""


def launcher_status(fields):
    try:
        words = shlex.split(fields.get("Exec", ""))
    except ValueError:
        words = []
    program = words[0] if words else ""
    if not program.startswith("/"):
        return {"path": program or None, "ok": False, "detail": "Exec가 절대 경로가 아닙니다"}
    path = system_path(program)
    ok = path.is_file() and os.access(path, os.X_OK)
    return {"path": program, "ok": ok, "detail": "" if ok else "실행 파일이 없거나 실행 권한이 없습니다"}


def other_sessions():
    ours = {Path(target).name for _, target, _ in SESSION_ENTRY if target.endswith(".desktop")}
    found = []
    for kind, directory in SESSION_DIRS:
        try:
            entries = sorted(system_path(directory).iterdir())
        except OSError:
            continue
        for path in entries:
            if path.suffix != ".desktop" or (kind == "wayland" and path.name in ours):
                continue
            try:
                fields = desktop_fields(read_limited(path).decode("utf-8", "replace"))
            except OSError:
                continue
            hidden = any(fields.get(key, "").lower() == "true" for key in ("Hidden", "NoDisplay"))
            names = [name.strip().lower() for name in fields.get("DesktopNames", "").split(";")]
            found.append({"path": f"{directory}/{path.name}", "name": fields.get("Name") or path.stem,
                          "kind": kind, "hidden": hidden, "marshmallow": "marshmallow" in names})
    return found


def display_manager():
    unit = None
    try:
        unit = Path(os.readlink(system_path("/etc/systemd/system/display-manager.service"))).name
    except OSError:
        try:
            # Debian and Ubuntu also record the choice here.
            program = read_limited(system_path("/etc/X11/default-display-manager"), 4096)
            unit = Path(program.decode("utf-8", "replace").strip()).name + ".service"
        except OSError:
            pass
    if not unit or unit == ".service":
        return {"unit": None, "name": None, "reads_session_files": None}
    key = unit[:-len(".service")] if unit.endswith(".service") else unit
    name, reads = DISPLAY_MANAGERS.get(key, (key, None))
    return {"unit": unit, "name": name, "reads_session_files": reads}


def session_requirements():
    """Reuse the installer's runtime probes: what a first login on this account still lacks."""
    _, runtime = ic.collect_report(native=True, runtime_only=True)
    required = [row for row in runtime if row["required"] and not row["ok"]]
    optional = [row for row in runtime if not row["required"] and not row["ok"]]
    optional += [ic.item(command, False, False, purpose + "에 필요") for command, purpose in LOCK_COMMANDS
                 if not shutil.which(command)]
    def names(rows):
        return [{"name": row["name"], "detail": row["detail"]} for row in rows]

    return {"ok": not required, "missing_required": names(required), "missing_optional": names(optional),
            "install_hints": ic.install_hints(required), "optional_hints": ic.install_hints(optional)}


def session_entry_status():
    files = []
    for source, target, mode in SESSION_ENTRY:
        state, detail = entry_state(system_path(target), (ROOT / source).read_bytes(), mode)
        files.append({"path": target, "source": str(ROOT / source), "mode": f"{mode:04o}",
                      "state": state, "detail": detail})
    bundled = desktop_fields((ROOT / SESSION_ENTRY[1][0]).read_text(encoding="utf-8"))
    fields = bundled
    if files[1]["state"] in ("same", "mode", "different"):
        try:
            fields = desktop_fields(read_limited(system_path(SESSION_ENTRY[1][1])).decode("utf-8", "replace"))
        except OSError:
            pass
    sessions = other_sessions()
    return {
        "schema_version": 1,
        "name": bundled.get("Name", ""),
        "registered": all(row["state"] == "same" for row in files),
        "files": files,
        "launcher": launcher_status(fields),
        "user_install": {"path": str(INSTALLED / SESSION), "ok": (INSTALLED / SESSION).is_file()},
        "other_sessions": sessions,
        "fallback_available": any(not row["hidden"] and not row["marshmallow"] for row in sessions),
        "display_manager": display_manager(),
        "default_session_changed": False,
        "requirements": session_requirements(),
    }


def session_entry_plan(status, remove=False, replace=False):
    """Commands without the sudo/pkexec prefix, and the files that need --replace or a look first."""
    commands, refused = [], []
    rows = list(zip(SESSION_ENTRY, status["files"]))
    for (_, target, mode), row in reversed(rows) if remove else rows:
        state, path = row["state"], str(system_path(target))
        if state == "unexpected" or (state == "different" and not replace):
            refused.append(row)
        elif remove and state != "absent":
            commands.append(["rm", "-f", "--", path])
        elif not remove and state != "same":
            commands.append(["install", "-D", "-m", f"{mode:04o}", "-T", "--", row["source"], path])
    return commands, refused


def describe_display_manager(manager):
    if manager["unit"] is None:
        return ["[확인 필요] 디스플레이 관리자를 찾지 못했습니다. 로그인 메뉴 없이 TTY에서 "
                "python3 -B laptop.py native로 시작할 수 있습니다."]
    line = f"[확인] 디스플레이 관리자 {manager['name']} ({manager['unit']})"
    if manager["reads_session_files"] is False:
        return [line, f"[확인 필요] {manager['name']}은 Wayland 세션 파일을 읽지 않아 로그인 메뉴에 나타나지 않을 수 있습니다."]
    if manager["reads_session_files"] is None:
        return [line, "[확인 필요] 세션 목록은 greeter 설정에 따라 다릅니다. "
                      "greeter가 /usr/share/wayland-sessions를 읽는지 확인하세요."]
    return [line]


def print_session_entry(status, plan=None):
    print("로그인 메뉴 항목", status["name"])
    for row in status["files"]:
        print(f"[{ENTRY_STATES[row['state']]}] {row['path']}" + (f" · {row['detail']}" if row["detail"] else ""))
    launcher = status["launcher"]
    if launcher["ok"]:
        print("[확인] 로그인 항목이 실행할 파일", launcher["path"])
    else:
        print("[확인 필요] 로그인 항목이 실행할 파일", launcher["path"] or "", "·", launcher["detail"])
    if status["user_install"]["ok"]:
        print("[확인] 이 계정의 설치본", status["user_install"]["path"])
    else:
        print("[확인 필요] 이 계정에는 설치본이 없어 이 항목으로 로그인하면 실패합니다. "
              "배포 폴더에서 python3 -B laptop.py install을 실행하세요. 다른 계정도 각자 설치해야 합니다.")
    for line in describe_display_manager(status["display_manager"]):
        print(line)
    print("기존 데스크톱 세션 (로그인 메뉴에서 선택해 돌아갈 수 있음)")
    for row in status["other_sessions"]:
        note = " · 숨김" if row["hidden"] else (" · Marshmallow" if row["marshmallow"] else "")
        print(f"  {row['name']} ({'Wayland' if row['kind'] == 'wayland' else 'X11'}) {row['path']}{note}")
    if not status["fallback_available"]:
        print("[확인 필요] 다른 데스크톱 세션 파일을 찾지 못했습니다. 등록 전에 TTY 로그인으로 돌아가는 방법을 확인하세요.")
    need = status["requirements"]
    print("첫 로그인 전 필요한 패키지")
    for row in need["missing_required"]:
        print(f"[필수 누락] {row['name']} {row['detail']}".rstrip())
    for row in need["missing_optional"]:
        print(f"[선택 누락] {row['name']} {row['detail']}".rstrip())
    if need["ok"] and not need["missing_optional"]:
        print("[확인] 세션 실행에 필요한 도구를 모두 찾았습니다.")
    for label, hints in (("필수", need["install_hints"]), ("선택", need["optional_hints"])):
        for family, command in hints.items():
            print(f"  {label} {'CachyOS/Arch' if family == 'arch' else family}: {command}")
    print("기본 로그인 세션은 바꾸지 않습니다.")
    if plan is None:
        action = "갱신" if any(row["state"] != "absent" for row in status["files"]) else "등록"
        if not status["registered"]:
            print(f"{action}할 명령은 python3 -B laptop.py session-entry --plan으로 확인하세요.")
        return
    commands, refused = plan
    for row in refused:
        print(f"[건너뜀] {row['path']} · {row['detail']}. 확인 후 덮어쓰거나 지우려면 --replace를 함께 사용하세요."
              if row["state"] == "different" else f"[중단] {row['path']} · {row['detail']}. 직접 확인하세요.")
    if not commands:
        print("실행할 명령이 없습니다.")
    for command in commands:
        print(shlex.join(["sudo", *command]))


def session_entry(plan=False, apply=False, remove=False, replace=False, as_json=False):
    status = session_entry_status()
    commands, refused = session_entry_plan(status, remove, replace)
    if not apply:
        if as_json:
            if plan:
                status["plan"] = [shlex.join(["sudo", *command]) for command in commands]
                status["refused"] = [row["path"] for row in refused]
            print(json.dumps(status, ensure_ascii=False, indent=2))
        else:
            print_session_entry(status, (commands, refused) if plan else None)
        return
    if refused:
        print_session_entry(status, (commands, refused))
        raise ValueError("기존 파일을 확인해야 해서 아무것도 바꾸지 않았습니다.")
    expected = "absent" if remove else "same"
    if commands:
        pkexec = shutil.which("pkexec")
        if not pkexec:
            for command in commands:
                print(shlex.join(["sudo", *command]))
            raise ValueError("pkexec이 없어 아무것도 바꾸지 않았습니다. 위 명령을 직접 확인하고 sudo로 실행하세요.")
        done = []
        for command in commands:
            program = shutil.which(command[0], path=SYSTEM_TOOLS)
            if not program:
                raise ValueError(f"{command[0]} 명령을 /usr/bin, /bin에서 찾을 수 없습니다.")
            print("관리자 인증 요청", shlex.join([program, *command[1:]]))
            if subprocess.run([pkexec, program, *command[1:]]).returncode:
                raise ValueError("관리자 인증이 취소되었거나 명령이 실패해 멈췄습니다. "
                                 + ("이미 바뀐 파일: " + ", ".join(done) if done else "아무것도 바꾸지 않았습니다."))
            done.append(command[-1])
        status = session_entry_status()
    wrong = [row["path"] for row in status["files"] if row["state"] != expected]
    if wrong:
        raise ValueError("다시 읽어 확인한 결과가 예상과 다릅니다. python3 -B laptop.py session-entry로 확인하세요. "
                         + ", ".join(wrong))
    if not commands:
        print("이미 " + ("제거되어" if remove else "배포본과 같아") + " 바꿀 것이 없습니다.")
    elif remove:
        print("로그인 메뉴 항목을 제거했습니다. 사용자 설치본은 그대로 둡니다.")
    else:
        print(f"로그인 메뉴에 {status['name']} 항목을 등록하고 다시 읽어 확인했습니다.")
        for line in describe_display_manager(status["display_manager"]):
            print(line)
        if not status["user_install"]["ok"]:
            print("[확인 필요] 이 계정에는 아직 설치본이 없습니다. python3 -B laptop.py install을 먼저 실행하세요.")
        print("로그아웃한 뒤 로그인 화면의 세션 선택에서 이 항목을 고르세요. 기존 데스크톱은 같은 곳에서 다시 고를 수 있습니다.")
    print("기본 로그인 세션은 바꾸지 않았습니다.")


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
    about = ("시스템 로그인 메뉴 항목의 상태, 다른 데스크톱 세션, 디스플레이 관리자와 "
             "첫 로그인 전 필요한 패키지를 보여 줍니다. 기본은 읽기 전용이며 기본 로그인 세션은 바꾸지 않습니다.")
    entry = actions.add_parser("session-entry", help=about, description=about, allow_abbrev=False)
    mode = entry.add_mutually_exclusive_group()
    mode.add_argument("--plan", action="store_true", help="등록·갱신(또는 --remove로 제거)에 필요한 명령만 출력")
    mode.add_argument("--apply", action="store_true", help="pkexec 관리자 인증으로 정해진 두 파일만 설치·제거하고 다시 확인")
    entry.add_argument("--remove", action="store_true", help="등록 대신 제거 (--plan 또는 --apply와 함께)")
    entry.add_argument("--replace", action="store_true", help="배포본과 내용이 다른 기존 파일도 덮어쓰거나 제거")
    entry.add_argument("--json", action="store_true", help="상태(--plan이면 명령 포함)를 JSON으로 출력")
    args = parser.parse_args(argv)
    action = args.action
    if action == "session-entry":
        if (args.remove or args.replace) and not (args.plan or args.apply):
            entry.error("--remove와 --replace는 --plan 또는 --apply와 함께 사용하세요.")
        if args.json and args.apply:
            entry.error("--json은 상태와 --plan에서 사용하세요.")
    if action != "check" and os.geteuid() == 0:
        raise ValueError("sudo 없이 일반 사용자 계정에서 실행하세요.")
    if action == "session-entry":
        session_entry(args.plan, args.apply, args.remove, args.replace, args.json)
        return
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
    print("로그인 메뉴 등록 상태와 등록 명령은 python3 -B laptop.py session-entry로 확인하세요.")
    print("기존 데스크톱으로 돌아가려면 로그아웃 후 로그인 메뉴에서 원래 세션을 선택하세요.")
    if action == "update" and checkpoint_path().is_dir():
        print("업데이트 뒤 시작하지 못하면 TTY에서 아래 명령으로 업데이트 전 설치본을 미리 보고 되돌릴 수 있습니다.")
        print(shlex.join(["python3", "-B", str(INSTALLED / "laptop.py"), "rollback"]))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"중단했습니다. {error}")
