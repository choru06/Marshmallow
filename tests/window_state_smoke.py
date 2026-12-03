#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Drive real windows in a private two-output virtual KWin session and check what the shell follows.

Windows are maximized, restored, minimized, tiled, made fullscreen, moved between desktops
and outputs and closed with KWin's own scripting and shortcuts; Show Desktop is toggled with
its global shortcut. After each step the shell's per-screen state is read over IPC, and the
shell's surfaces must stay on screen through Show Desktop. Nothing here touches the caller's
session, settings or devices."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "companion-shell/shell.qml"
SCRIPT_NAME = "org.marshmallow.windowstate"
WARNINGS = ("Binding loop detected", "TypeError", "ReferenceError", "Unable to assign", "is not defined")
FIXTURE = """import QtQuick
import QtQuick.Window
Window {
    readonly property var args: Qt.application.arguments
    readonly property string mode: args[args.length - 1]
    title: args[args.length - 2]
    width: 320
    height: 200
    color: "#fff1f4"
    visibility: mode === "max" ? Window.Maximized : mode === "full" ? Window.FullScreen : Window.Windowed
}
"""


def main():
    qml = shutil.which("qml6") or shutil.which("qml")
    for tool in ("qs", "kwin_wayland", "dbus-daemon", "busctl"):
        if not shutil.which(tool):
            print(f"건너뜀: {tool}을(를) 찾을 수 없습니다.")
            return 0
    if not qml:
        print("건너뜀: qml6을 찾을 수 없습니다.")
        return 0
    work = Path(tempfile.mkdtemp(prefix="mm-winstate-"))
    runtime = Path(tempfile.mkdtemp(prefix="mmw-", dir="/tmp"))
    env = {"PATH": os.defpath + ":/usr/bin", "LANG": "ko_KR.UTF-8", "XDG_RUNTIME_DIR": str(runtime),
           "DBUS_SESSION_BUS_ADDRESS": f"unix:path={runtime}/bus", "XDG_DATA_DIRS": "/usr/local/share:/usr/share",
           "XDG_SESSION_TYPE": "wayland", "QT_QPA_PLATFORM": "wayland", "QT_QUICK_BACKEND": "software",
           "LIBGL_ALWAYS_SOFTWARE": "1", "NO_AT_BRIDGE": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    for key, name in (("HOME", "home"), ("XDG_CONFIG_HOME", "config"), ("XDG_CACHE_HOME", "cache"),
                      ("XDG_DATA_HOME", "data"), ("XDG_STATE_HOME", "state")):
        (work / name).mkdir()
        env[key] = str(work / name)
    (work / "config/marshmallow-touch.json").write_text('{"shellNotifications": true}', encoding="utf-8")
    (work / "Fixture.qml").write_text(FIXTURE, encoding="utf-8")
    conf = work / "bus.conf"
    conf.write_text('<busconfig><type>session</type><listen>' + env["DBUS_SESSION_BUS_ADDRESS"]
                    + '</listen><policy context="default"><allow own="*"/><allow send_destination="*"/>'
                      '<allow receive_sender="*"/></policy></busconfig>', encoding="utf-8")
    procs = []
    windows = {}
    failures = []

    def start(args, log, extra=None):
        proc = subprocess.Popen(args, env={**env, **(extra or {})}, cwd=work, stdout=open(work / log, "ab"),
                                stderr=subprocess.STDOUT)
        procs.append(proc)
        return proc

    def wait(test, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if test():
                return True
            time.sleep(0.1)
        return test()

    def call(*args):
        return subprocess.run(["busctl", "--user", "--auto-start=no", *args], env=env, cwd=work,
                              text=True, capture_output=True, timeout=10).stdout.strip()

    def kwin_log():
        return (work / "kwin.log").read_text(errors="replace")

    script_serial = [0]

    def kwin(body, keep=False):
        """Run JavaScript inside the private KWin. `win(name)` finds a fixture window."""
        script_serial[0] += 1
        name = f"mm.test.step{script_serial[0]}"
        path = work / f"{name}.js"
        path.write_text("function win(title) { return workspace.windowList().find(w => String(w.caption) === title); }\n"
                        + body + "\n", encoding="utf-8")
        reply = call("call", "org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", "loadScript", "ss",
                     str(path), name).split()
        if len(reply) != 2:
            raise SystemExit(f"KWin이 시험 스크립트를 불러오지 못했습니다: {name}")
        number = reply[1]
        call("call", "org.kde.KWin", f"/Scripting/Script{number}", "org.kde.kwin.Script", "run")
        # A reused script number can name another script; start() runs every loaded one.
        call("call", "org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", "start")
        if not keep:
            time.sleep(0.15)
            call("call", "org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", "unloadScript", "s", name)

    def shortcut(label):
        call("call", "org.kde.kglobalaccel", "/component/kwin", "org.kde.kglobalaccel.Component",
             "invokeShortcut", "s", label)

    def ipc(*args):
        try:
            return subprocess.run(["qs", "ipc", "--path", str(SHELL), *args], env=env, cwd=work,
                                  text=True, capture_output=True, timeout=6).stdout.strip()
        except subprocess.TimeoutExpired:
            return "timeout"

    def report(screen):
        try:
            return json.loads(ipc("call", "dock-" + screen, "windowReport"))
        except ValueError:
            return {}

    def expect(label, first, second, fullscreen=False, windows=None, showing=False):
        """Wait for both screens to settle on the expected state, then require it to stay."""
        def matches():
            a, b = report("Virtual-0"), report("Virtual-1")
            ok = (a.get("source") == "kwin" and a.get("maximized") is first and b.get("maximized") is second
                  and a.get("fullscreen") is fullscreen and a.get("showingDesktop") is showing
                  and (windows is None or a.get("windows") == windows))
            return ok
        ok = wait(matches, 5)
        if ok:
            time.sleep(0.3)
            ok = matches()
        a, b = report("Virtual-0"), report("Virtual-1")
        print(("통과" if ok else "실패"), label, "" if ok else f"{a} {b}")
        if not ok:
            failures.append(label)

    def open_window(title, mode="normal"):
        windows[title] = start([qml, str(work / "Fixture.qml"), title, mode], f"window-{title}.log")
        if not wait(lambda: title in call("call", "org.kde.KWin", "/WindowsRunner", "org.kde.krunner1",
                                          "Match", "s", title), 10):
            raise SystemExit(f"창이 열리지 않았습니다: {title}")

    def start_shell():
        start(["qs", "--path", str(SHELL)], "qs.log")
        if not wait(lambda: "target dock-Virtual-1" in ipc("show"), 20):
            raise SystemExit("셸이 시작되지 않았습니다.\n" + (work / "qs.log").read_text(errors="replace")[-2000:])

    def script_loaded():
        return call("call", "org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", "isScriptLoaded", "s",
                    SCRIPT_NAME) == "b true"

    try:
        start(["dbus-daemon", "--nofork", "--config-file=" + str(conf)], "bus.log")
        if not wait(lambda: (runtime / "bus").is_socket(), 10):
            raise SystemExit("D-Bus가 시작되지 않았습니다.")
        start(["kwin_wayland", "--virtual", "--width", "1280", "--height", "800", "--output-count", "2",
               "--socket", "mm-winstate", "--no-lockscreen", "--no-kactivities"], "kwin.log",
              {"QT_LOGGING_RULES": "js.debug=true", "QT_FORCE_STDERR_LOGGING": "1"})
        if not wait(lambda: (runtime / "mm-winstate").is_socket(), 20):
            raise SystemExit("가상 KWin이 시작되지 않았습니다.")
        env["WAYLAND_DISPLAY"] = "mm-winstate"
        if not wait(lambda: call("call", "org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", "isScriptLoaded",
                                 "s", SCRIPT_NAME).startswith("b "), 20):
            raise SystemExit("가상 KWin의 스크립트 기능이 준비되지 않았습니다.")
        time.sleep(0.5)
        kwin('if (workspace.desktops.length < 2) workspace.createDesktop(1, "둘째");'
             'workspace.currentDesktop = workspace.desktops[0];')
        # Already maximized before the shell starts.
        open_window("mm-big", "max")
        open_window("mm-small")
        open_window("mm-other")
        kwin('for (const w of ["mm-big", "mm-small", "mm-other"].map(win))'
             ' workspace.sendClientToScreen(w, workspace.screens.find(o => o.name === "Virtual-0"));')
        start_shell()

        expect("시작할 때 이미 최대화된 창", True, False, windows=3)
        # The flat bar is drawn 32px tall, but its chips stay full-size touch targets.
        targets = report("Virtual-0").get("targets", {})
        ok = report("Virtual-0").get("flatBar") is True and bool(targets) and min(targets.values()) >= 44
        print(("통과" if ok else "실패"), "납작한 막대의 칩도 44px 이상 누를 수 있음", "" if ok else targets)
        if not ok:
            failures.append("flat bar touch targets")
        kwin('workspace.activeWindow = win("mm-small");')
        expect("작은 창이 활성이고 최대화 창은 뒤에", True, False, windows=3)
        ipc("call", "dock-Virtual-0", "showControls")
        expect("셸 시트가 키보드를 잡아도 그대로", True, False, windows=3)
        ipc("call", "dock-Virtual-0", "closePage")
        kwin('win("mm-big").minimized = true;')
        expect("최대화 창 최소화", False, False, windows=2)
        kwin('win("mm-big").minimized = false;')
        expect("최소화 해제", True, False, windows=3)

        # Show Desktop: nothing counts as maximized, and every shell surface stays mapped.
        kwin('for (const w of workspace.stackingOrder) w.hiddenByShowDesktopChanged.connect(() =>'
             ' console.log("MM-HIDDEN " + w.resourceClass + " " + w.windowType));', keep=True)
        shortcut("Show Desktop")
        expect("바탕 화면 보기", False, False, windows=0, showing=True)
        hidden = [line for line in kwin_log().splitlines() if "MM-HIDDEN" in line]
        shell_hidden = [line for line in hidden if "MM-HIDDEN quickshell" in line]
        apps_hidden = [line for line in hidden if "MM-HIDDEN quickshell" not in line]
        ok = not shell_hidden and len(apps_hidden) >= 3
        print(("통과" if ok else "실패"), "바탕 화면 보기에서 셸 표면 유지", "" if ok else hidden)
        if not ok:
            failures.append("show-desktop surfaces")
        kwin('console.log("MM-TYPES " + JSON.stringify(workspace.stackingOrder.filter(w => String(w.resourceClass)'
             ' === "quickshell").map(w => w.windowType)));')
        types = next((json.loads(line.split("MM-TYPES ", 1)[1]) for line in reversed(kwin_log().splitlines())
                      if "MM-TYPES " in line), [])
        # 0 is a normal window, the only kind Show Desktop hides.
        ok = bool(types) and 0 not in types
        print(("통과" if ok else "실패"), "셸 표면이 일반 창이 아님", "" if ok else types)
        if not ok:
            failures.append("surface types")
        shortcut("Show Desktop")
        expect("바탕 화면 보기 해제", True, False, windows=3)

        kwin('win("mm-big").desktops = [workspace.desktops[1]];')
        expect("최대화 창을 다른 데스크톱으로", False, False, windows=2)
        kwin('workspace.currentDesktop = workspace.desktops[1];')
        expect("그 데스크톱으로 전환", True, False, windows=1)
        kwin('workspace.currentDesktop = workspace.desktops[0];'
             'win("mm-big").desktops = [workspace.desktops[0]];')
        expect("원래 데스크톱으로", True, False, windows=3)

        kwin('workspace.sendClientToScreen(win("mm-big"), workspace.screens.find(o => o.name === "Virtual-1"));')
        expect("최대화 창을 다른 화면으로", False, True, windows=2)
        kwin('workspace.sendClientToScreen(win("mm-big"), workspace.screens.find(o => o.name === "Virtual-0"));')
        expect("원래 화면으로", True, False, windows=3)

        kwin('win("mm-big").setMaximize(false, false);')
        expect("최대화 해제", False, False, windows=3)

        kwin('workspace.activeWindow = win("mm-small");')
        shortcut("Window Maximize")
        expect("키보드로 최대화", True, False, windows=3)
        shortcut("Window Maximize")
        expect("키보드로 복원", False, False, windows=3)
        shortcut("Window Quick Tile Left")
        expect("왼쪽 절반 타일은 최대화가 아님", False, False, windows=3)
        shortcut("Window Quick Tile Right")
        expect("오른쪽 절반 타일은 최대화가 아님", False, False, windows=3)
        kwin('win("mm-small").setMaximize(true, true);')
        expect("타일 창 최대화", True, False, windows=3)
        kwin('win("mm-small").setMaximize(false, false);')
        expect("타일 창 복원", False, False, windows=3)
        kwin('win("mm-small").setMaximize(true, false);')
        expect("세로로만 최대화는 최대화가 아님", False, False, windows=3)
        kwin('win("mm-small").setMaximize(false, false);')

        kwin('win("mm-other").fullScreen = true;')
        expect("전체 화면", True, False, fullscreen=True, windows=3)
        kwin('win("mm-other").fullScreen = false;')
        expect("전체 화면 해제", False, False, windows=3)

        kwin('const w = win("mm-small"); for (let i = 0; i < 6; ++i) w.setMaximize(i % 2 === 0, i % 2 === 0);')
        expect("빠르게 여러 번 바꾼 뒤 복원", False, False, windows=3)
        kwin('const w = win("mm-small"); for (let i = 0; i < 7; ++i) w.setMaximize(i % 2 === 0, i % 2 === 0);')
        expect("빠르게 여러 번 바꾼 뒤 최대화", True, False, windows=3)
        windows.pop("mm-small").terminate()
        expect("최대화 창 닫기", False, False, windows=2)

        # The KWin script is unloaded behind the shell's back: the helper loads it again.
        kwin('win("mm-big").setMaximize(true, true);')
        expect("다시 최대화", True, False, windows=2)
        call("call", "org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", "unloadScript", "s", SCRIPT_NAME)
        ok = wait(script_loaded, 6)
        print(("통과" if ok else "실패"), "KWin 스크립트를 내려도 다시 불러옴")
        if not ok:
            failures.append("script reload")
        kwin('win("mm-big").setMaximize(false, false);')
        expect("다시 불러온 스크립트가 보고", False, False, windows=2)
        kwin('win("mm-big").setMaximize(true, true);')
        expect("다시 불러온 스크립트가 최대화 보고", True, False, windows=2)

        # The shell restarts: its helper unloads the script, and the new one reads current state.
        shell = next(proc for proc in procs if proc.args[:1] == ["qs"])
        shell.terminate()
        shell.wait(timeout=5)
        ok = wait(lambda: not script_loaded(), 5)
        print(("통과" if ok else "실패"), "셸이 끝나면 KWin 스크립트도 내림")
        if not ok:
            failures.append("script unload")
        start_shell()
        expect("셸을 다시 시작해도 최대화 상태", True, False, windows=2)

        log = (work / "qs.log").read_text(errors="replace")
        lines = log.splitlines()
        errors = [line for line in lines if "ERROR" in line and "pipewire" not in line]
        errors += [line + " " + (lines[n + 1] if n + 1 < len(lines) else "") for n, line in enumerate(lines)
                   if "WARN" in line and any(text in line for text in WARNINGS)]
        for line in errors[-10:]:
            print(line)
        failures.extend(errors[:1])
    finally:
        for proc in reversed(procs):
            if proc.poll() is None:
                proc.terminate()
        for proc in procs:
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                proc.kill()
        shutil.rmtree(runtime, ignore_errors=True)
        if failures and os.environ.get("MM_KEEP_LOGS"):
            print("기록:", work)
        else:
            shutil.rmtree(work, ignore_errors=True)
    print(f"창 상태 점검: {'실패 ' + str(len(failures)) if failures else '모두 통과'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
