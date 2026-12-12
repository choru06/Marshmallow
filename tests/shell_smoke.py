#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check shell pages in a private virtual KWin session or two headless Marshmallow outputs.

A page whose contents stall never finishes loading. That has happened once, so this
check opens each page the way a user would and asks the shell whether the sheet exists.
Nothing here touches the caller's session, settings or devices."""
import argparse
import json
import math
import os
from motion_report import one_report, island_geometry_pass, island_finish_cache_pass
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "companion-shell/shell.qml"
PAGES = (("showControls", "controls"), ("showCalendar", "controls"), ("showAppearance", "appearance"), ("showMotion", "motion"),
         ("showWidgets", "appearance"), ("showIslandSettings", "appearance"), ("showProfiles", "appearance"),
         ("showApps", "apps"), ("showWindows", "windows"), ("showNotifications", "notifications"),
         ("showMemo", "memo"), ("showTasks", "tasks"), ("showAppLab", "app-lab"),
         ("showWeather", "weather"), ("showTools", "tools"), ("showCapture", "capture"),
         ("showTips", "tips"), ("showDock", ""))
# Keep the same route set when comparing revisions at either readiness endpoint.
COMMON_PAGES = (("showApps", "apps"), ("showControls", "controls"),
                ("showAppearance", "appearance"), ("showMotion", "motion"))
# Warnings that always mean a QML mistake rather than a missing host service.
WARNINGS = ("Binding loop detected", "TypeError", "ReferenceError", "Unable to assign", "is not defined")


def summarize_samples(samples, expected):
    """Keep partial samples for diagnosis, but label incomplete series."""
    ordered = sorted(samples)
    return {"samples": samples, "expected": expected, "complete": len(samples) == expected,
            "p50": ordered[math.ceil(len(ordered) * 0.50) - 1] if ordered else None,
            "p95": ordered[math.ceil(len(ordered) * 0.95) - 1] if ordered else None}


def main(argv=None):
    # A skip must never look like coverage: CI asks for the runtime explicitly.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-runtime", action="store_true")
    parser.add_argument("--marshmallow-headless", action="store_true",
                        help="exercise two docks and the native calculator using this Python and "
                             "MARSHMALLOW_COMPOSITOR_BIN / MARSHMALLOW_DAEMON (default: PATH)")
    parser.add_argument("--latency-report", action="store_true",
                        help="report IPC-observed startup and first/repeated page-open latency")
    parser.add_argument("--latency-repeats", type=int, default=20,
                        help="repeated opens per selected page (2–100)")
    parser.add_argument("--latency-poll-ms", type=int, default=20,
                        help="poll interval for latency observations (10–1000 ms)")
    parser.add_argument("--latency-common", action="store_true",
                        help="measure only common routes")
    parser.add_argument("--latency-page-load", action="store_true",
                        help="measure common routes at pageLoadState instead of pageState")
    parser.add_argument("--shell-root", type=Path, default=ROOT,
                        help="checkout containing companion-shell/shell.qml")
    args = parser.parse_args(argv)
    if args.marshmallow_headless and args.latency_report and not args.latency_common:
        parser.error("standalone latency measurement requires --latency-common")
    if args.latency_common and not args.latency_report:
        parser.error("--latency-common requires --latency-report")
    if args.latency_page_load and not args.latency_common:
        parser.error("--latency-page-load requires --latency-common")
    shell = args.shell_root.resolve() / "companion-shell/shell.qml"
    endpoint = "pageLoadState" if args.latency_report and (args.latency_page_load or not args.latency_common) else "pageState"
    pages = COMMON_PAGES if args.latency_common else PAGES
    if not 2 <= args.latency_repeats <= 100:
        parser.error("--latency-repeats must be 2–100")
    if not 10 <= args.latency_poll_ms <= 1000:
        parser.error("--latency-poll-ms must be 10–1000")
    require = args.require_runtime
    poll_seconds = args.latency_poll_ms / 1000 if args.latency_report else 0.1
    latency = {"schemaVersion": 2, "backend": "software", "compositor": "virtual-kwin",
               "outputSize": [1280, 800], "pollIntervalMs": round(poll_seconds * 1000),
               "repeats": args.latency_repeats, "readinessEndpoint": endpoint,
               "sessionMode": "plasma-compat", "commonRoutes": args.latency_common,
               "startupIpcMs": None,
               "firstPageMs": {}, "repeatPageMs": {}}
    if args.marshmallow_headless:
        latency.update(compositor="marshmallow-headless", sessionMode="standalone", outputSize=[1024, 768])

    def emit_latency(failures, skipped=False):
        if args.latency_report:
            print("MM-LATENCY " + json.dumps({"complete": not failures and not skipped,
                  "skipped": skipped, "failures": failures, **latency}, separators=(",", ":")))

    executables = {}
    tools = {"qs": "qs"}
    if args.marshmallow_headless:
        tools["compositor"] = os.environ.get("MARSHMALLOW_COMPOSITOR_BIN") or "marshmallow-compositor"
        tools["daemon"] = os.environ.get("MARSHMALLOW_DAEMON") or "marshmallow-daemon"
    else:
        tools["kwin_wayland"] = "kwin_wayland"
    tools["dbus-daemon"] = "dbus-daemon"
    for name, tool in tools.items():
        path = shutil.which(tool)
        if not path:
            print(f"{'실패' if require else '건너뜀'}: {tool}을(를) 찾을 수 없습니다.")
            emit_latency(["missing runtime: " + tool], skipped=not require)
            return int(require)
        executables[name] = os.path.abspath(path)
    if not shell.is_file():
        print("실패: 셸을 찾을 수 없습니다.", shell)
        emit_latency(["missing shell: " + str(shell)])
        return 1
    work = Path(tempfile.mkdtemp(prefix="mm-smoke-"))
    runtime = Path(tempfile.mkdtemp(prefix="mms-", dir="/tmp"))
    env = {"PATH": os.defpath + ":/usr/bin", "LANG": "ko_KR.UTF-8", "XDG_RUNTIME_DIR": str(runtime),
           "DBUS_SESSION_BUS_ADDRESS": f"unix:path={runtime}/bus", "XDG_DATA_DIRS": "/usr/local/share:/usr/share",
           "XDG_SESSION_TYPE": "wayland", "QT_QPA_PLATFORM": "wayland", "QT_QUICK_BACKEND": "software",
           "LIBGL_ALWAYS_SOFTWARE": "1", "NO_AT_BRIDGE": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    for key, name in (("HOME", "home"), ("XDG_CONFIG_HOME", "config"), ("XDG_CACHE_HOME", "cache"),
                      ("XDG_DATA_HOME", "data"), ("XDG_STATE_HOME", "state")):
        (work / name).mkdir()
        env[key] = str(work / name)
    (work / "config/marshmallow-touch.json").write_text('{"shellNotifications": true, "material": "pudding", "graphicsQuality": "balanced"}', encoding="utf-8")
    conf = work / "bus.conf"
    conf.write_text('<busconfig><type>session</type><listen>' + env["DBUS_SESSION_BUS_ADDRESS"]
                    + '</listen><policy context="default"><allow own="*"/><allow send_destination="*"/>'
                      '<allow receive_sender="*"/></policy></busconfig>', encoding="utf-8")
    procs = []

    def start(command, log, cwd=work):
        with (work / log).open("wb") as output:
            proc = subprocess.Popen(command, env=env, cwd=cwd, stdout=output, stderr=subprocess.STDOUT)
        procs.append(proc)
        return proc

    def wait(test, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if args.marshmallow_headless:
                for proc in procs:
                    if proc.poll() is not None:
                        raise SystemExit(f"실행 중 종료 ({proc.returncode}): {' '.join(proc.args)}")
            if test():
                return True
            time.sleep(poll_seconds)
        return False

    def ipc(*command):
        try:
            result = subprocess.run([executables["qs"], "ipc", "--path", str(shell), *command], env=env, cwd=work,
                                    text=True, capture_output=True, timeout=6)
            if args.marshmallow_headless and result.returncode and command[0] != "show":
                raise SystemExit(f"qs ipc {' '.join(command)} ({result.returncode}): {result.stderr or result.stdout}")
            return result.stdout.strip()
        except subprocess.TimeoutExpired:
            if args.marshmallow_headless:
                raise
            return "timeout"

    def exercise_pages(target):
        for call, page in pages:
            ipc("call", target, "closePage")
            if args.latency_report:
                if not wait(lambda: ipc("call", target, endpoint) == ":empty", 5):
                    failures.append("first page close " + call)
                    break
            else:
                time.sleep(0.5)
            opened_at = time.monotonic()
            ipc("call", target, call)
            expected = page + ":ready" if page else ":empty"
            ready = wait(lambda: ipc("call", target, endpoint) == expected, 5)
            if args.latency_report and ready and page:
                latency["firstPageMs"][call] = round((time.monotonic() - opened_at) * 1000, 3)
            print(("통과" if ready else "실패"), call)
            if not ready:
                failures.append(call)
                break  # a stalled shell answers nothing further
        if not failures and args.latency_report:
            # Start each measured request with the previous sheet destroyed.
            # Include IPC round trips and polling, not compositor presentation.
            for call, page in COMMON_PAGES:
                samples = []
                for _ in range(args.latency_repeats):
                    ipc("call", target, "closePage")
                    if not wait(lambda: ipc("call", target, endpoint) == ":empty", 5):
                        failures.append("latency close " + page)
                        break
                    opened_at = time.monotonic()
                    ipc("call", target, call)
                    if not wait(lambda: ipc("call", target, endpoint) == page + ":ready", 5):
                        failures.append("latency open " + page)
                        break
                    samples.append(round((time.monotonic() - opened_at) * 1000, 3))
                latency["repeatPageMs"][page] = summarize_samples(samples, args.latency_repeats)
                if failures:
                    break

    def run_marshmallow():
        compositor = executables["compositor"]
        env.update(LANG="C.UTF-8", MARSHMALLOW_STANDALONE="1", MARSHMALLOW_COMPOSITOR="marshmallow",
                   MARSHMALLOW_COMPOSITOR_BIN=compositor, MARSHMALLOW_DAEMON=executables["daemon"],
                   XDG_CURRENT_DESKTOP="marshmallow", XDG_SESSION_DESKTOP="marshmallow",
                   DBUS_SYSTEM_BUS_ADDRESS=f"unix:path={runtime}/no-system-bus")
        start([compositor, "--backend", "headless", "--no-autostart", "--socket", "mm-smoke",
               "--size", "1024x768", "--headless-output", "800x600@60000"], "compositor.log")
        if not wait(lambda: (runtime / "mm-smoke").is_socket(), 20):
            raise SystemExit("Marshmallow가 시작되지 않았습니다.")
        env["WAYLAND_DISPLAY"] = "mm-smoke"
        startup_at = time.monotonic()
        start([executables["qs"], "--path", str(shell)], "qs.log")

        def msg(*command):
            result = subprocess.run([compositor, "msg", *command], env=env, cwd=work, text=True,
                                    capture_output=True, timeout=6)
            try:
                reply = json.loads(result.stdout)
            except ValueError:
                reply = None
            if result.returncode or not isinstance(reply, dict) or reply.get("ok") is not True:
                raise SystemExit(f"msg {' '.join(command)} ({result.returncode}): {result.stderr or result.stdout}")
            return reply

        def records(kind, *fields):
            rows = msg(kind).get(kind)
            if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
                raise SystemExit(f"msg {kind}: {rows!r}")
            return [tuple(row.get(key) for key in fields) for row in rows]

        def expect(label, read, expected, timeout=5):
            actual = None

            def matches():
                nonlocal actual
                actual = read()
                return actual == expected

            if not wait(matches, timeout):
                raise SystemExit(f"{label}: 기대 {expected!r}, 실제 {actual!r}")
            print("통과", label, actual)

        def docks():
            return sorted(line.split()[1] for line in ipc("show").splitlines() if line.startswith("target dock-"))

        outputs = [("HEADLESS-1", 1024, 768), ("HEADLESS-2", 800, 600)]
        targets = ["dock-" + name for name, _, _ in outputs]
        expect("Quickshell", docks, targets, 20)
        latency["startupIpcMs"] = round((time.monotonic() - startup_at) * 1000, 3)
        expect("msg outputs", lambda: records("outputs", "name", "width", "height"), outputs)
        if args.latency_report:
            exercise_pages(targets[0])
            if failures:
                raise SystemExit("독립 세션 화면 준비 시간 측정 실패")
            ipc("call", targets[0], "closePage")
            expect("close after measurement", lambda: ipc("call", targets[0], endpoint), ":empty")
        for target, call, page in ((targets[0], "showControls", "controls"), (targets[1], "showWindows", "windows")):
            ipc("call", target, call)
            expect(f"{target} {call}", lambda: ipc("call", target, "pageState"), page + ":ready")
            ipc("call", target, "closePage")
            expect(f"{target} closePage", lambda: ipc("call", target, "pageState"), ":empty")

        def windows():
            return records("windows", "app_id", "workspace", "focused")

        calculator = start([sys.executable, "-m", "apps.native", "calculator"], "calculator.log", cwd=shell.parents[1])
        app = "org.marshmallow.calculator"
        expect("msg windows", windows, [(app, 1, True)], 15)
        # A responsive compositor alone doesn't verify the paired shell daemon.
        probe = subprocess.run([executables["daemon"], "--probe"], env=env, cwd=work,
                               capture_output=True, text=True, timeout=10)
        try:
            record = json.loads(probe.stdout)
        except ValueError:
            record = None
        if (probe.returncode or not isinstance(record, dict) or record.get("ok") is not True
                or record.get("backend") != "marshmallow" or record.get("windowCount") != 1):
            raise SystemExit(f"창 데몬 응답 오류 ({probe.returncode}) {probe.stderr or probe.stdout}")
        print("통과", "marshmallow-daemon --probe", record["windowCount"])

        def placement():
            # Use the centre of the committed window. The shell's reserved
            # space and client decorations can change the exact coordinates.
            return [(x + width / 2 >= outputs[0][1], maximized, fullscreen, focused)
                    for x, width, maximized, fullscreen, focused in
                    records("windows", "x", "width", "maximized", "fullscreen", "focused")]

        for action, second, maximized, fullscreen in (
                ("move-to-output-next", True, False, False),
                ("toggle-fullscreen", True, False, True),
                ("toggle-fullscreen", True, False, False),
                ("move-to-output-previous", False, False, False),
                ("toggle-maximize", False, True, False),
                ("toggle-maximize", False, False, False)):
            msg("action", action)
            expect(action, placement, [(second, maximized, fullscreen, True)])

        msg("action", "move-to-workspace-2")
        expect("move-to-workspace-2", windows, [(app, 2, False)])
        msg("action", "workspace-2")
        expect("workspace-2", windows, [(app, 2, True)])
        msg("action", "close")
        if calculator.wait(timeout=5) != 0:
            raise SystemExit(f"계산기 종료 코드 {calculator.returncode}")
        procs.remove(calculator)
        expect("close", windows, [])
        for target in targets:
            expect(f"{target} pageState", lambda: ipc("call", target, "pageState"), ":empty")

    def busctl(*args):
        return subprocess.run(["busctl", "--user", "--auto-start=no", "call", *args], env=env, cwd=work,
                              text=True, capture_output=True, timeout=10).stdout.strip()

    def kwin_script(name, body):
        path = work / (name + ".js")
        path.write_text(body, encoding="utf-8")
        busctl("org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", "loadScript", "ss", str(path), name)
        # start() runs every loaded script; a reused script number cannot run the wrong one.
        busctl("org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", "start")

    def show_desktop_keeps_shell(target):
        """Meta+D hides application windows. KWin hides a layer surface as well unless its
        namespace makes it a dock or desktop, so every shell surface must stay mapped."""
        kwin_script("mm.smoke.watch", 'for (const w of workspace.stackingOrder) w.hiddenByShowDesktopChanged.connect('
                                      '() => console.log("MM-HIDDEN " + w.resourceClass));'
                                      'console.log("MM-TYPES " + JSON.stringify(workspace.stackingOrder.filter('
                                      'w => String(w.resourceClass) === "quickshell").map(w => w.windowType)));')
        shortcut = ("org.kde.kglobalaccel", "/component/kwin", "org.kde.kglobalaccel.Component", "invokeShortcut", "s",
                    "Show Desktop")
        busctl(*shortcut)
        shown = wait(lambda: busctl("org.kde.KWin", "/KWin", "org.freedesktop.DBus.Properties", "Get", "ss",
                                    "org.kde.KWin", "showingDesktop") == "v b true", 5)
        time.sleep(0.5)
        alive = ipc("call", target, "pageState") == ":empty"
        busctl(*shortcut)
        log = (work / "kwin.log").read_text(errors="replace")
        hidden = [line for line in log.splitlines() if "MM-HIDDEN quickshell" in line]
        types = next((line.split("MM-TYPES ", 1)[1] for line in log.splitlines() if "MM-TYPES " in line), "")
        # Window type 0 is a normal window, the kind Show Desktop hides.
        ok = shown and alive and not hidden and types.startswith("[") and "0" not in types.strip("[]").split(",")
        print("통과" if ok else "실패", "바탕 화면 보기에서 셸 유지", "" if ok else f"{shown} {alive} {hidden} {types}")
        return ok

    def run_kwin():
        procs.append(subprocess.Popen(
            [executables["kwin_wayland"], "--virtual", "--width", "1280", "--height", "800", "--socket", "mm-smoke",
             "--no-lockscreen", "--no-kactivities"], cwd=work, stdout=open(work / "kwin.log", "wb"),
            stderr=subprocess.STDOUT, env={**env, "QT_LOGGING_RULES": "js.debug=true", "QT_FORCE_STDERR_LOGGING": "1"}))
        if not wait(lambda: (runtime / "mm-smoke").is_socket(), 20):
            raise SystemExit("가상 KWin이 시작되지 않았습니다.")
        env["WAYLAND_DISPLAY"] = "mm-smoke"
        time.sleep(1.5)
        startup_at = time.monotonic()
        start([executables["qs"], "--path", str(shell)], "qs.log")
        target = ""

        def found():
            nonlocal target
            target = next((line.split()[1] for line in ipc("show").splitlines() if line.startswith("target dock-")), "")
            return bool(target)

        if not wait(found, 20):
            raise SystemExit("셸이 시작되지 않았습니다.\n" + (work / "qs.log").read_text(errors="replace")[-2000:])
        latency["startupIpcMs"] = round((time.monotonic() - startup_at) * 1000, 3)
        exercise_pages(target)
        if not failures and not args.latency_common:
            # Global toggles reach the output in use and close what they opened.
            ipc("call", target, "closePage")
            time.sleep(0.5)
            output = ipc("call", "marshmallow", "activeOutput")
            ok = output == target[len("dock-"):]
            for call, page in (("toggleApps", "apps"), ("toggleControls", "controls"), ("toggleWindows", "windows")):
                ipc("call", "marshmallow", call)
                ok = ok and wait(lambda: ipc("call", target, "pageState") == page + ":ready", 5)
                ipc("call", "marshmallow", call)
                ok = ok and wait(lambda: ipc("call", target, "pageState") == ":empty", 5)
            log = (work / "qs.log").read_text(errors="replace")
            # The dock's window cycling needs Plasma's task model to have loaded.
            ok = ok and "task model unavailable" not in log
            print("통과" if ok else "실패", "전역 단축 동작", "" if ok else output)
            if not ok:
                failures.append("global toggles")
        if not failures and not args.latency_common:
            # Close the last sheet and show and hide the island so their windows
            # hide after their own animations, where binding loops used to appear.
            ipc("call", target, "closePage")
            ipc("call", target, "startTimer", "5")
            time.sleep(1.5)
            # Exercise the actual native window, not the extracted QML fixture.
            # Virtual KWin timing is deliberately not a physical FPS threshold.
            armed = ipc("call", target, "beginIslandMotionProbe", "59.94") == "armed"
            valid = False
            if armed:
                for _ in range(4):
                    ipc("call", target, "toggleIsland")
                    time.sleep(0.85)
                try:
                    report = one_report(json.loads(ipc("call", target, "endIslandMotionProbe")))
                    valid = (island_geometry_pass(report) and island_finish_cache_pass(report)
                             and report["targetHz"] == 59.94
                             and report["context"]["graphicsQuality"] in ("simple", "balanced", "precise")
                             and json.loads(ipc("call", target, "endIslandMotionProbe")).get("error") == "no-frame-samples")
                    print("Qt 창 치수", report.get("ownerGeometry"), "콜백", report["statistics"]["count"])
                    print("Qt 장식 캐시", report.get("finishRaster"))
                except (ValueError, KeyError, TypeError):
                    pass
            print("통과" if valid else "실패", "실제 가상 Wayland 아일랜드 크기 및 장식 캐시 불변")
            if not valid:
                failures.append("island owner geometry")
            ipc("call", target, "cancelTimer")
            time.sleep(1.5)
            if not show_desktop_keeps_shell(target):
                failures.append("show desktop")

    failures = []
    try:
        start([executables["dbus-daemon"], "--nofork", "--config-file=" + str(conf)], "bus.log")
        if not wait(lambda: (runtime / "bus").is_socket(), 10):
            raise SystemExit("D-Bus가 시작되지 않았습니다.")
        if args.marshmallow_headless:
            run_marshmallow()
        else:
            run_kwin()
        log = (work / "qs.log").read_text(errors="replace")
        lines = log.splitlines()
        if args.marshmallow_headless:
            # Qt applications can report QML errors without Quickshell's WARN prefix.
            lines.extend((work / "calculator.log").read_text(errors="replace").splitlines())
            errors = [line for line in lines if "ERROR" in line and not (
                "quickshell.service.pipewire.loop" in line and "Failed to connect pipewire context" in line)]
        else:
            errors = [line for line in lines if "ERROR" in line and "pipewire" not in line]
        # A warning line is followed by its QML location; report both.
        errors += [line + " " + (lines[n + 1] if n + 1 < len(lines) else "") for n, line in enumerate(lines)
                   if (args.marshmallow_headless or "WARN" in line) and any(text in line for text in WARNINGS)]
        for line in errors[-10:]:
            print(line)
        failures.extend(errors[:1])
    except (SystemExit, OSError, subprocess.SubprocessError) as exc:
        # Report startup/IPC failures too, instead of exiting without JSON.
        failures.append(str(exc))
        print("실패:", exc)
        if args.marshmallow_headless:
            for log in work.glob("*.log"):
                print(log.name, log.read_text(errors="replace")[-2000:])
    finally:
        for proc in reversed(procs):
            proc.terminate()
        for proc in procs:
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        shutil.rmtree(runtime, ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)
    emit_latency(failures)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
