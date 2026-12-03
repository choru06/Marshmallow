#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""A small, optional graphical front door for the existing user-only installers.

``--check --json`` deliberately needs only Python's standard library.  The GUI
is imported lazily, and installation always uses the existing dry-run/apply
commands rather than a second implementation of their transaction logic.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
from typing import Callable, Mapping

ROOT = Path(__file__).resolve().parent
THEME_RECEIPT = ".marshmallow-0.1.0.receipt.json"
TOUCH_VERSION = "0.1.0"
TOUCH_RECEIPT = f"marshmallow-touch/.{TOUCH_VERSION}.touch-receipt.json"
ACTIONS = ("theme-install", "touch-install", "theme-remove", "touch-remove", "touch-update")
# Lines touch_session.py prints; the tests run the real tool to keep them in step.
TOUCH_UNCHANGED = "변경할 설치 항목이 없습니다."
TOUCH_UPDATED = "업데이트를 완료했습니다."
TOUCH_RESTARTED = "터치 셸을 다시 시작했습니다."


@dataclass(frozen=True)
class Check:
    key: str
    label: str
    state: str
    detail: str


@dataclass(frozen=True)
class Report:
    checks: tuple[Check, ...]
    theme_ready: bool
    touch_ready: bool
    gui_available: bool
    theme_recorded: bool
    touch_recorded: bool
    data_home: str
    config_home: str


@dataclass(frozen=True)
class Plan:
    action: str
    title: str
    summary: str
    command: tuple[str, ...]
    cwd: str
    apply_flags: tuple[str, ...] = ("--apply",)


@dataclass(frozen=True)
class Result:
    ok: bool
    applied: bool
    phase: str
    message: str
    output: str
    returncode: int
    pending: bool = False  # A touch update preview found something to apply.


@dataclass(frozen=True)
class TouchUpdate:
    installed: bool
    pending: bool
    preview: Result | None


def homes(env: Mapping[str, str] | None = None) -> tuple[Path, Path]:
    env = os.environ if env is None else env
    home = Path(env.get("HOME") or Path.home())
    data = Path(env.get("XDG_DATA_HOME") or home / ".local/share")
    config = Path(env.get("XDG_CONFIG_HOME") or home / ".config")
    if not data.is_absolute() or not config.is_absolute():
        raise ValueError("사용자 설정 폴더의 경로를 확인해 주세요. XDG 경로는 절대 경로여야 합니다.")
    return data, config


def _version(command: str, runner: Callable = subprocess.run) -> str:
    try:
        result = runner([command, "--version"], capture_output=True, text=True,
                        timeout=4, check=False)
        return (result.stdout or "") + (result.stderr or "") if result.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def inspect_environment(*, root: Path = ROOT, env: Mapping[str, str] | None = None,
                        platform: str | None = None, which: Callable | None = None,
                        runner: Callable = subprocess.run,
                        gui_available: bool | None = None) -> Report:
    """Read capabilities and receipt presence without creating any user files."""
    env = os.environ if env is None else env
    which = which or (lambda command: shutil.which(command, path=env.get("PATH", "")))
    platform = sys.platform if platform is None else platform
    checks: list[Check] = []
    linux = platform.startswith("linux")
    checks.append(Check("linux", "운영체제", "ready" if linux else "blocked",
                        "Linux를 사용하고 있어요." if linux else "이 테마는 Linux에서 사용할 수 있어요."))

    plasma = which("plasmashell")
    version = _version(plasma, runner) if plasma else ""
    match = re.search(r"(?:plasmashell\s+)?(\d+)\.\d+(?:\.\d+)?", version)
    plasma6 = bool(match and match.group(1) == "6")
    checks.append(Check("plasma", "바탕화면 환경", "ready" if plasma6 else "blocked",
                        "KDE Plasma 6를 확인했어요." if plasma6 else
                        "KDE Plasma 6를 확인하지 못했어요. 다른 바탕화면 환경에는 적용할 수 없어요."))

    source_ok = (root / "manage.py").is_file() and (root / "data").is_dir()
    checks.append(Check("source", "테마 파일", "ready" if source_ok else "blocked",
                        "압축을 푼 테마 폴더를 찾았어요." if source_ok else
                        "테마 파일이 모자라요. 압축을 모두 풀고 폴더 안에서 다시 열어 주세요."))

    try:
        data, config = homes(env)
        paths_ok = True
        checks.append(Check("paths", "설치 위치", "ready",
                            "현재 사용자 계정에만 추가해요. 관리자 암호는 필요하지 않아요."))
    except ValueError as error:
        data, config, paths_ok = Path("/nonexistent"), Path("/nonexistent"), False
        checks.append(Check("paths", "설치 위치", "blocked", str(error)))

    session = env.get("XDG_CURRENT_DESKTOP", "").upper().split(":")
    in_kde = "KDE" in session or env.get("KDE_FULL_SESSION", "").lower() == "true"
    display = env.get("WAYLAND_DISPLAY", "")
    socket = Path(display) if display.startswith("/") else Path(env.get("XDG_RUNTIME_DIR", "/nonexistent")) / display
    try:
        wayland = bool(display and stat.S_ISSOCK(socket.stat().st_mode))
    except OSError:
        wayland = False
    shell_tools = all(which(command) for command in ("qs", "python3", "busctl"))
    touch_source = (root / "touch_session.py").is_file() and (root / "companion-shell/start.sh").is_file()
    touch_ready = linux and plasma6 and paths_ok and in_kde and wayland and shell_tools and touch_source
    if touch_ready:
        touch_detail = "선택 기능인 터치 셸도 시험해 볼 수 있어요."
    elif not shell_tools:
        touch_detail = "터치 셸에는 Quickshell(qs), Python 3(python3), busctl이 필요해요. 기본 테마와는 별도예요."
    else:
        touch_detail = "터치 셸은 Plasma의 Wayland 로그인 화면에서 시험할 수 있어요. 기본 테마와는 별도예요."
    checks.append(Check("touch", "터치 셸 · 선택 기능", "ready" if touch_ready else "optional", touch_detail))
    if gui_available is None:
        gui_available = importlib.util.find_spec("PySide6") is not None
    checks.append(Check("gui", "시작 화면", "ready" if gui_available else "optional",
                        "그래픽 시작 화면을 열 수 있어요." if gui_available else
                        "그래픽 시작 화면에는 Python용 PySide6가 필요해요. 환경 확인은 계속 사용할 수 있어요."))
    return Report(tuple(checks), linux and plasma6 and source_ok and paths_ok, touch_ready,
                  gui_available, paths_ok and (data / THEME_RECEIPT).is_file(),
                  paths_ok and (data / TOUCH_RECEIPT).is_file(), str(data), str(config))


def build_plan(action: str, *, root: Path = ROOT, env: Mapping[str, str] | None = None,
               autostart: bool = False, desktop_font: bool = False, gtk3: bool = False) -> Plan:
    if action not in ACTIONS:
        raise ValueError("알 수 없는 작업이에요.")
    data, config = homes(env)
    is_touch = action.startswith("touch-")
    operation = action.rpartition("-")[2]
    if operation != "install" and (autostart or desktop_font or gtk3):
        raise ValueError("제거하거나 업데이트할 항목은 설치 기록에서 확인해요. 추가 옵션은 사용할 수 없어요.")
    command = [sys.executable, "-B", str(root / ("touch_session.py" if is_touch else "manage.py")),
               operation, "--data-home", str(data)]
    if is_touch:
        command += ["--config-home", str(config)]
        if autostart:
            command.append("--autostart")
        if desktop_font:
            command.append("--desktop-font")
        if gtk3:
            command.append("--gtk3")
    apply_flags = ("--apply",)
    if operation == "update":
        command.append("--details")
        apply_flags = ("--apply", "--restart")
    titles = {"theme-install": "테마 파일 추가", "touch-install": "터치 셸 추가",
              "theme-remove": "테마 파일 제거", "touch-remove": "터치 셸 제거", "touch-update": "터치 셸 업데이트"}
    summaries = {
        "theme-install": "색상·아이콘·배경·창 장식을 사용자 폴더에 추가해요. 이어서 모양을 선택해 주세요.",
        "touch-install": "터치 셸을 사용자 폴더에 추가해요. 자동 시작은 직접 선택한 경우에만 켜져요.",
        "theme-remove": "설치 기록에 있는 테마 파일을 제거해요. 먼저 다른 테마와 배경을 선택해 주세요.",
        "touch-remove": "터치 셸과 함께 설치했던 선택 항목을 제거해요. 개인 설정은 보관해요.",
        "touch-update": "설치된 터치 셸을 이 폴더의 파일로 갱신해요. 실행 중이었다면 다시 시작해요.",
    }
    return Plan(action, titles[action], summaries[action], tuple(command), str(root), apply_flags)


def run_plan(plan: Plan, *, apply: bool = False, confirmed_removal: bool = False,
             runner: Callable = subprocess.run, env: Mapping[str, str] | None = None) -> Result:
    """Every apply gets a fresh dry-run; a failed preflight never reaches apply."""
    if apply and plan.action.endswith("-remove") and not confirmed_removal:
        return Result(False, False, "confirmation", "다른 테마를 선택하고 터치 셸을 닫았는지 확인해 주세요.", "", 2)
    output: list[str] = []
    for phase in (("preview", "apply") if apply else ("preview",)):
        command = list(plan.command) + (list(plan.apply_flags) if phase == "apply" else [])
        try:
            result = runner(command, cwd=plan.cwd, env=None if env is None else dict(env),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", check=False)
        except OSError as error:
            return Result(False, False, phase, "작업을 열지 못했어요. 아래 내용을 확인해 주세요.",
                          "\n".join(output + [str(error)]), 1)
        output.append(result.stdout or "")
        if result.returncode != 0:
            if plan.action == "touch-update" and TOUCH_UPDATED in output[-1].splitlines():
                # The files were replaced; only starting the shell again failed.
                return Result(False, True, phase,
                              "파일은 업데이트했지만 터치 셸을 다시 시작하지 못했어요. 아래 실행 명령을 확인해 주세요.",
                              "\n".join(output), result.returncode)
            return Result(False, False, phase,
                          "파일을 확인하다 멈췄어요. 아래 내용을 확인하고 다시 시도해 주세요." if phase == "preview"
                          else "작업이 끝나지 않았어요. 설치 기록과 복구 안내를 확인해 주세요.",
                          "\n".join(output), result.returncode)
    if plan.action == "touch-update":
        return _touch_update_result(apply, output)
    message = "파일 준비가 끝났어요. 다음으로 원하는 모양을 선택해 주세요." if plan.action == "theme-install" else "작업을 마쳤어요."
    return Result(True, apply, "apply" if apply else "preview",
                  message if apply else "추가하거나 제거할 파일을 확인했어요. 아직 바뀐 것은 없어요.",
                  "\n".join(output), 0)


def _touch_update_result(apply: bool, output: list[str]) -> Result:
    lines = output[-1].splitlines()
    pending = not apply and TOUCH_UNCHANGED not in lines
    if TOUCH_UNCHANGED in lines:
        message = "설치된 터치 셸이 이 폴더의 파일과 같아요. 바꿀 것이 없어요."
    elif not apply:
        message = "업데이트할 내용을 확인했어요. 아직 바뀐 것은 없어요."
    elif TOUCH_RESTARTED in lines:
        message = "터치 셸을 업데이트하고 다시 시작했어요."
    else:
        message = "터치 셸을 업데이트했어요. 다음에 열 때부터 적용돼요."
    return Result(True, apply, "apply" if apply else "preview", message, "\n".join(output), 0, pending)


def preview_touch_update(*, root: Path = ROOT, env: Mapping[str, str] | None = None,
                         runner: Callable = subprocess.run) -> Result:
    """``touch_session.py update --details``: reads and compares, writes nothing."""
    return run_plan(build_plan("touch-update", root=root, env=env), runner=runner, env=env)


def apply_touch_update(*, root: Path = ROOT, env: Mapping[str, str] | None = None,
                       runner: Callable = subprocess.run) -> Result:
    """A fresh preview, then ``update --apply --restart``; all safety checks are the installer's."""
    return run_plan(build_plan("touch-update", root=root, env=env), apply=True, runner=runner, env=env)


def check_touch_update(*, root: Path = ROOT, env: Mapping[str, str] | None = None,
                       runner: Callable = subprocess.run) -> TouchUpdate:
    """Whether the touch shell has an install record and this folder would change it."""
    data, _ = homes(env)
    if not (data / TOUCH_RECEIPT).is_file():
        return TouchUpdate(False, False, None)
    preview = preview_touch_update(root=root, env=env, runner=runner)
    return TouchUpdate(True, preview.pending, preview)


def settings_command(which: Callable = shutil.which) -> list[str] | None:
    command = which("kcmshell6")
    return [command, "kcm_lookandfeel"] if command else None


def missing_gui() -> int:
    message = ("마시멜로 시작 화면에는 Python용 PySide6가 필요해요.\n"
               "배포판의 소프트웨어 앱에서 PySide6를 찾아 설치한 뒤 다시 열어 주세요.\n"
               "패키지 이름은 배포판마다 달라요. 자세한 안내는 docs/GETTING-STARTED.ko.md에 있어요.\n\n"
               "터미널에서 python3 start_here.py --check로 환경만 확인할 수도 있어요.")
    print(message, file=sys.stderr)
    for name, arguments in (("kdialog", ["--title", "마시멜로 시작하기", "--error", message]),
                            ("zenity", ["--error", "--title=마시멜로 시작하기", "--text=" + message])):
        command = shutil.which(name)
        if command and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            try:
                subprocess.run([command, *arguments], check=False)
            except OSError:
                continue
            break
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="마시멜로 환경 확인과 그래픽 시작 화면")
    parser.add_argument("--check", action="store_true", help="설치하지 않고 환경만 확인")
    parser.add_argument("--json", action="store_true", help="환경/작업 결과를 JSON으로 출력")
    parser.add_argument("--perform", choices=ACTIONS, help=argparse.SUPPRESS)
    parser.add_argument("--apply", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--confirm-removal", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--autostart", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--desktop-font", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--gtk3", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.check and args.perform:
        parser.error("--check와 --perform은 함께 사용할 수 없어요.")
    if args.perform:
        try:
            plan = build_plan(args.perform, autostart=args.autostart,
                              desktop_font=args.desktop_font, gtk3=args.gtk3)
            result = run_plan(plan, apply=args.apply, confirmed_removal=args.confirm_removal)
        except ValueError as error:
            result = Result(False, False, "preview", str(error), "", 2)
        if args.json:
            print(json.dumps(asdict(result), ensure_ascii=False))
        else:
            print(result.message)
            print(result.output)
        return 0 if result.ok else 1
    if args.check:
        report = inspect_environment()
        if args.json:
            print(json.dumps(asdict(report), ensure_ascii=False))
        else:
            for check in report.checks:
                print(f"{check.label}: {check.detail}")
        return 0
    if args.apply or args.confirm_removal or args.autostart or args.desktop_font or args.gtk3 or args.json:
        parser.error("이 옵션은 작업을 선택한 경우에만 사용할 수 있어요.")
    try:
        from setup_ui import launch
    except ImportError:
        return missing_gui()
    return launch()


if __name__ == "__main__":
    sys.exit(main())
