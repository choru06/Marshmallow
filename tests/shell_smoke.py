#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Open every shell page in a private virtual KWin session and check that its sheet is built.

A page whose contents stall never finishes loading. That has happened once, so this
check opens each page the way a user would and asks the shell whether the sheet exists.
Nothing here touches the caller's session, settings or devices."""
import argparse
import math
import os
import json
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
# The original and optimized revisions both expose pageState for these routes.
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


def read_process_memory(pid, proc_root=Path("/proc")):
    """Linux shell-process RSS in KiB, not child processes or GPU memory."""
    fields = {}
    for line in (proc_root / str(pid) / "status").read_text(encoding="utf-8").splitlines():
        name, _, value = line.partition(":")
        if name in ("VmRSS", "VmHWM"):
            parts = value.split()
            if len(parts) == 2 and parts[1] == "kB" and parts[0].isdigit():
                fields[name] = int(parts[0])
    if set(fields) != {"VmRSS", "VmHWM"} or fields["VmRSS"] <= 0 or fields["VmHWM"] <= 0:
        raise ValueError("missing process RSS/HWM: " + str(pid))
    return {"rssKiB": fields["VmRSS"], "peakRssKiB": fields["VmHWM"]}


def summarize_memory(samples, expected):
    """Compare closed-page checkpoints; do not call RSS growth a memory leak."""
    complete = len(samples) == expected
    return {"complete": complete, "expected": expected, "samples": samples,
            "closedGrowthKiB": samples[-1]["rssKiB"] - samples[0]["rssKiB"] if complete else None,
            "observedPeakRssKiB": max((s["peakRssKiB"] for s in samples), default=None)}


def main(argv=None):
    # A skip must never look like coverage: CI asks for the runtime explicitly.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-runtime", action="store_true")
    parser.add_argument("--latency-report", action="store_true",
                        help="report IPC-observed startup and first/repeated page-open latency")
    parser.add_argument("--latency-repeats", type=int, default=20,
                        help="repeated opens per selected page (2–100)")
    parser.add_argument("--latency-poll-ms", type=int, default=20,
                        help="poll interval for latency observations (10–1000 ms)")
    parser.add_argument("--latency-common", action="store_true",
                        help="measure only common routes with the legacy pageState endpoint")
    parser.add_argument("--shell-root", type=Path, default=ROOT,
                        help="checkout containing companion-shell/shell.qml")
    parser.add_argument("--memory-cycles", type=int, default=0,
                        help="after latency checks, repeat four common page opens/closes (0–200 cycles)")
    parser.add_argument("--memory-settle-ms", type=int, default=500,
                        help="closed checkpoint settle time (100–5000 ms)")
    args = parser.parse_args(argv)
    if not 0 <= args.memory_cycles <= 200 or not 100 <= args.memory_settle_ms <= 5000:
        parser.error("memory-cycles 0–200, memory-settle-ms 100–5000")
    if args.memory_cycles and not args.latency_report:
        parser.error("--memory-cycles requires --latency-report")
    if args.latency_common and not args.latency_report:
        parser.error("--latency-common requires --latency-report")
    shell = args.shell_root.resolve() / "companion-shell/shell.qml"
    endpoint = "pageLoadState" if args.latency_report and not args.latency_common else "pageState"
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
    memory_samples = []
    if args.memory_cycles:
        latency["memory"] = {"scope": "shell-process-only", "unit": "KiB",
                             "cycles": args.memory_cycles, "settleMs": args.memory_settle_ms}

    def emit_latency(failures, skipped=False):
        if args.memory_cycles:
            latency["memory"].update(summarize_memory(memory_samples, args.memory_cycles + 1))
        if args.latency_report:
            print("MM-LATENCY " + json.dumps({"complete": not failures and not skipped,
                  "skipped": skipped, "failures": failures, **latency}, separators=(",", ":")))

    executables = {}
    for tool in ("qs", "kwin_wayland", "dbus-daemon"):
        executables[tool] = shutil.which(tool)
        if not executables[tool]:
            print(f"{'실패' if require else '건너뜀'}: {tool}을(를) 찾을 수 없습니다.")
            emit_latency(["missing runtime: " + tool], skipped=not require)
            return int(require)
    if not shell.is_file():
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

    def start(args, log):
        with (work / log).open("wb") as output:
            proc = subprocess.Popen(args, env=env, cwd=work, stdout=output, stderr=subprocess.STDOUT)
        procs.append(proc)
        return proc

    def wait(test, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if test():
                return True
            time.sleep(poll_seconds)
        return False

    def ipc(*args):
        try:
            return subprocess.run([executables["qs"], "ipc", "--path", str(shell), *args], env=env, cwd=work,
                                  text=True, capture_output=True, timeout=6).stdout.strip()
        except subprocess.TimeoutExpired:
            return "timeout"

    def busctl(*args):
        return subprocess.run(["busctl", "--user", "--auto-start=no", "call", *args], env=env, cwd=work,
                              text=True, capture_output=True, timeout=10).stdout.strip()

    def kwin_script(name, body):
        path = work / (name + ".js")
        path.write_text(body, encoding="utf-8")
        busctl("org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", "loadScript", "ss", str(path), name)
        # start() runs every loaded script; a reused script number cannot run the wrong one.
        busctl("org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", "start")

    def show_desktop_keeps_shell():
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

    failures = []
    try:
        start([executables["dbus-daemon"], "--nofork", "--config-file=" + str(conf)], "bus.log")
        if not wait(lambda: (runtime / "bus").is_socket(), 10):
            raise SystemExit("D-Bus가 시작되지 않았습니다.")
        procs.append(subprocess.Popen(
            [executables["kwin_wayland"], "--virtual", "--width", "1280", "--height", "800", "--socket", "mm-smoke",
             "--no-lockscreen", "--no-kactivities"], cwd=work, stdout=open(work / "kwin.log", "wb"),
            stderr=subprocess.STDOUT, env={**env, "QT_LOGGING_RULES": "js.debug=true", "QT_FORCE_STDERR_LOGGING": "1"}))
        if not wait(lambda: (runtime / "mm-smoke").is_socket(), 20):
            raise SystemExit("가상 KWin이 시작되지 않았습니다.")
        env["WAYLAND_DISPLAY"] = "mm-smoke"
        time.sleep(1.5)
        startup_at = time.monotonic()
        shell_process = start([executables["qs"], "--path", str(shell)], "qs.log")
        target = ""

        def found():
            nonlocal target
            target = next((line.split()[1] for line in ipc("show").splitlines() if line.startswith("target dock-")), "")
            return bool(target)

        if not wait(found, 20):
            raise SystemExit("셸이 시작되지 않았습니다.\n" + (work / "qs.log").read_text(errors="replace")[-2000:])
        latency["startupIpcMs"] = round((time.monotonic() - startup_at) * 1000, 3)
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
        if not failures and args.memory_cycles:
            # Separate from timed opens: the RSS reads and settle delays do
            # not enter the latency samples. Each checkpoint is fully closed.
            def checkpoint(cycle):
                ipc("call", target, "closePage")
                if not wait(lambda: ipc("call", target, endpoint) == ":empty", 5):
                    raise ValueError("memory checkpoint close " + str(cycle))
                time.sleep(args.memory_settle_ms / 1000)
                if shell_process.poll() is not None:
                    raise ValueError("shell process exited during memory measurement")
                memory_samples.append({"cycle": cycle, **read_process_memory(shell_process.pid)})

            checkpoint(0)
            for cycle in range(1, args.memory_cycles + 1):
                for call, page in COMMON_PAGES:
                    ipc("call", target, call)
                    if not wait(lambda: ipc("call", target, endpoint) == page + ":ready", 5):
                        raise ValueError("memory open " + page + " cycle " + str(cycle))
                    ipc("call", target, "closePage")
                    if not wait(lambda: ipc("call", target, endpoint) == ":empty", 5):
                        raise ValueError("memory close " + page + " cycle " + str(cycle))
                checkpoint(cycle)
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
            armed = ipc("call", target, "beginIslandMotionProbe", "60") == "armed"
            valid = False
            if armed:
                for _ in range(4):
                    ipc("call", target, "toggleIsland")
                    time.sleep(0.85)
                try:
                    report = one_report(json.loads(ipc("call", target, "endIslandMotionProbe")))
                    valid = island_geometry_pass(report) and island_finish_cache_pass(report)
                    print("Qt 창 치수", report.get("ownerGeometry"), "콜백", report["statistics"]["count"])
                    print("Qt 장식 캐시", report.get("finishRaster"))
                except (ValueError, KeyError, TypeError):
                    pass
            print("통과" if valid else "실패", "실제 가상 Wayland 아일랜드 크기 및 장식 캐시 불변")
            if not valid:
                failures.append("island owner geometry")
            ipc("call", target, "cancelTimer")
            time.sleep(1.5)
            if not show_desktop_keeps_shell():
                failures.append("show desktop")
        log = (work / "qs.log").read_text(errors="replace")
        lines = log.splitlines()
        errors = [line for line in lines if "ERROR" in line and "pipewire" not in line]
        # A warning line is followed by its QML location; report both.
        errors += [line + " " + (lines[n + 1] if n + 1 < len(lines) else "") for n, line in enumerate(lines)
                   if "WARN" in line and any(text in line for text in WARNINGS)]
        for line in errors[-10:]:
            print(line)
        failures.extend(errors[:1])
    except (SystemExit, OSError, ValueError, subprocess.SubprocessError) as exc:
        # Report startup/IPC failures too, instead of exiting without JSON.
        failures.append(str(exc))
        print("실패:", exc)
    finally:
        for proc in reversed(procs):
            proc.terminate()
        for proc in procs:
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                proc.kill()
        shutil.rmtree(runtime, ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)
    emit_latency(failures)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
