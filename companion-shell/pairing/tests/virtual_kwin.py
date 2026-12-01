#!/usr/bin/env python3
"""Verify actual Wayland window frames in two private virtual KWin 6 sessions."""
import argparse
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import ExitStack, contextmanager


HERE = Path(__file__).resolve().parent
PAIRCTL = HERE.parent / "backend" / "pairctl.py"
FIXTURE = HERE / "FixtureWindow.qml"
TITLES = {"first": '첫째 창 · "우유"', "second": "둘째 창 · <크림>", "third": "세 번째 창",
          "minimum": "최소 크기 창", "maximized": "최대화 창", "fullscreen": "전체 화면 창",
          "dialog": "대화 상자", "bounded": "넓은 칸 전용 창", "large": "700픽셀 창"}


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def until(read, ready, label, seconds=8):
    deadline = time.monotonic() + seconds
    latest = None
    while time.monotonic() < deadline:
        latest = read()
        if ready(latest):
            return latest
        time.sleep(0.10)
    raise AssertionError(f"{label}: {latest!r}")


@contextmanager
def child(args, env, log):
    with log.open("wb") as stream:
        proc = subprocess.Popen(args, env=env, cwd=log.parent, stdout=stream, stderr=stream)
        try:
            yield proc
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def bus(env, path, interface, method, *args):
    cmd = ["busctl", "--address=" + env["DBUS_SESSION_BUS_ADDRESS"], "--timeout=4s", "--json=short",
           "call", "org.kde.KWin", path, interface, method, *args]
    reply = subprocess.run(cmd, env=env, text=True, capture_output=True, timeout=6, check=True)
    return json.loads(reply.stdout)["data"][0] if reply.stdout.strip() else None


@contextmanager
def virtual_screen(folder, width, height, outputs=1):
    folder.mkdir()
    # Wayland socket paths must fit sockaddr_un. Never inherit the caller's display or D-Bus.
    with tempfile.TemporaryDirectory(prefix="mmp-", dir="/tmp") as runtime, ExitStack() as processes:
        env = {"PATH": os.defpath, "LANG": "C.UTF-8", "XDG_RUNTIME_DIR": runtime,
               "DBUS_SESSION_BUS_ADDRESS": f"unix:path={runtime}/bus",
               "DBUS_SYSTEM_BUS_ADDRESS": f"unix:path={runtime}/no-system-bus",
               "XDG_DATA_DIRS": "/usr/local/share:/usr/share", "XDG_SESSION_TYPE": "wayland",
               "QT_QPA_PLATFORM": "wayland", "QT_QUICK_BACKEND": "software",
               "LIBGL_ALWAYS_SOFTWARE": "1", "NO_AT_BRIDGE": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        for key, name in (("HOME", "home"), ("XDG_CONFIG_HOME", "config"),
                          ("XDG_CACHE_HOME", "cache"), ("XDG_DATA_HOME", "data"),
                          ("XDG_STATE_HOME", "state"), ("XDG_CONFIG_DIRS", "system-config"), ("TMPDIR", "tmp")):
            location = folder / name
            location.mkdir(mode=0o700)
            env[key] = str(location)
        # No service directories: this private bus will not auto-launch a desktop or portals.
        config = folder / "bus.conf"
        config.write_text('<busconfig><type>session</type><listen>' + env["DBUS_SESSION_BUS_ADDRESS"]
                          + '</listen><policy context="default"><allow own="*"/>'
                            '<allow send_destination="*"/><allow receive_sender="*"/>'
                            '</policy></busconfig>', encoding="utf-8")
        daemon = processes.enter_context(child(["dbus-daemon", "--nofork", "--config-file=" + str(config)],
                                               env, folder / "bus.log"))
        until(lambda: (daemon.poll(), (Path(runtime) / "bus").is_socket()),
              lambda status: status == (None, True), "private D-Bus socket")
        kwin = processes.enter_context(child(["kwin_wayland", "--virtual", "--width", str(width),
                     "--height", str(height), "--output-count", str(outputs), "--socket", "pair-wayland", "--no-lockscreen",
                     "--no-global-shortcuts", "--no-kactivities"], env, folder / "kwin.log"))
        until(lambda: (kwin.poll(), (Path(runtime) / "pair-wayland").is_socket()),
              lambda status: status == (None, True), "virtual KWin Wayland socket")
        env["WAYLAND_DISPLAY"] = "pair-wayland"
        yield env, processes


def runner_ids(env):
    try:
        rows = bus(env, "/WindowsRunner", "org.kde.krunner1", "Match", "s", "window")
    except subprocess.CalledProcessError:
        # The Wayland socket can be ready before KWin exports /WindowsRunner.
        return {}
    return {row[1]: row[0][2:].strip("{}").lower() for row in rows if row[0].startswith("0_")}


def window_info(env, window_id):
    info = bus(env, "/KWin", "org.kde.KWin", "getWindowInfo", "s", window_id)
    return {key: value["data"] for key, value in info.items()}


def geometry(env, window_id):
    info = window_info(env, window_id)
    return [info[key] for key in ("x", "y", "width", "height")]


def same_frames(actual, expected):
    # QRectF arithmetic may report 800.0000000000001 on one side of a split.
    return actual.keys() == expected.keys() and all(
        math.isclose(a, b, abs_tol=1e-7, rel_tol=0) for key in actual
        for a, b in zip(actual[key], expected[key], strict=True))


def pairctl(env, *arguments):
    command = [sys.executable, str(PAIRCTL), *arguments]
    proc = subprocess.run(command, env=env, text=True, capture_output=True, timeout=20)
    try:
        return json.loads(proc.stdout)
    except ValueError as exc:
        raise AssertionError(f"{arguments[0]} returned {proc.returncode}: {proc.stderr!r}") from exc


def start_fixtures(env, processes, folder, roles):
    qml = shutil.which("qml6", path=env["PATH"]) or shutil.which("qml", path=env["PATH"])
    require(qml, "The Qt 6 qml runtime is required.")
    for role in roles:
        processes.enter_context(child([qml, str(FIXTURE), "--", role], env, folder / (role + ".log")))
    # Identify our clients independently of pairctl so that a missing fixture fails the test.
    discovered = until(lambda: runner_ids(env), lambda ids: all(TITLES[role] in ids for role in roles),
                       "map Wayland fixtures", seconds=25)
    return {role: discovered[TITLES[role]] for role in roles}


def target_frames(before, width, height, order, ratio):
    a, b = (int(weight) for weight in ratio.split(":"))
    landscape = width >= height
    extent = width if landscape else height
    first = extent * a // (a + b)
    frames = before.copy()
    if landscape:
        frames[order[0]] = [0, 0, first, height]
        frames[order[1]] = [first, 0, extent - first, height]
    else:
        frames[order[0]] = [0, 0, width, first]
        frames[order[1]] = [0, first, width, extent - first]
    return frames


def verify_screen(folder, width, height):
    with virtual_screen(folder, width, height) as (env, processes):
        ids = start_fixtures(env, processes, folder, [role for role in TITLES if role != "large"])

        def frame_snapshot():
            return {key: geometry(env, wid) for key, wid in ids.items()}

        before = frame_snapshot()
        listing = pairctl(env, "list")
        require(listing.get("ok") and listing.get("capability"), listing)
        rows = {item["id"]: item for item in listing["windows"]}
        eligible = {wid for wid, row in rows.items() if row["eligible"]}
        require(all(ids[key] in eligible for key in ("first", "second", "third")), listing)
        require(not listing.get("canRestore"), listing)
        reasons = {}
        for key, code in (("minimum", "too-small"), ("maximized", "maximized"),
                          ("fullscreen", "fullscreen"), ("dialog", "special")):
            row = rows.get(ids[key])
            if key == "dialog" and row is None:  # A compositor can classify a transient as non-normal.
                reasons[key] = "omitted"
                continue
            require(row and not row["eligible"] and row["code"] == code and row["reason"], (key, row))
            reasons[key] = row["code"]
        require(window_info(env, ids["dialog"])["hasTransientParent"], "fixture has no transient parent")

        response = pairctl(env, "pair", ids["first"], ids["second"])
        require(response.get("ok"), response)
        expected = target_frames(before, width, height, ("first", "second"), "1:1")
        paired = until(frame_snapshot, lambda frames: same_frames(frames, expected), "paired geometry")
        require(pairctl(env, "list").get("canRestore"), "paired windows were not available for restoration")
        busy = pairctl(env, "pair", ids["first"], ids["third"])
        require(busy.get("code") == "active-pair" and same_frames(frame_snapshot(), paired), busy)
        restored_reply = pairctl(env, "restore")
        require(restored_reply.get("ok"), restored_reply)
        restored = until(frame_snapshot, lambda frames: same_frames(frames, before), "restored geometry")
        require(not pairctl(env, "list").get("canRestore"), "successful restore still available")

        cases = {"duplicate": ids["first"], "unlisted": str(uuid.uuid4()), "caption": TITLES["second"]}
        cases.update({key: ids[key] for key in ("minimum", "maximized", "fullscreen", "dialog")})
        refusals = {}
        for key, other in cases.items():
            response = pairctl(env, "pair", ids["first"], other)
            require(response.get("ok") is False and response.get("message"), (key, response))
            require(same_frames(frame_snapshot(), before), f"{key} changed an existing window")
            refusals[key] = response.get("code")
        def layout(command, targets):
            reply = pairctl(env, *command)
            require(reply.get("ok"), (command, reply))
            measured = until(frame_snapshot, lambda actual: same_frames(actual, targets), str(command[0]))
            return {key: measured[key] for key in ("first", "second", "third", "bounded")}

        order = ("first", "second")
        swapped = ("second", "first")
        sequence = {"1:1": layout(("pair", ids["first"], ids["second"], "1:1"), expected)}
        sequence["swap"] = layout(("swap",), target_frames(before, width, height, swapped, "1:1"))
        for ratio in ("2:1", "1:2"):
            sequence[ratio] = layout(("ratio", ratio), target_frames(before, width, height, swapped, ratio))
        sequence["swap_at_1:2"] = layout(("swap",), target_frames(before, width, height, order, "1:2"))
        sequence["restored"] = layout(("restore",), before)

        limited = target_frames(before, width, height, ("bounded", "third"), "2:1")
        pairctl(env, "list")
        limit_results = {"paired_2:1": layout(("pair", ids["bounded"], ids["third"], "2:1"), limited)}
        for action in (("ratio", "1:2"), ("swap",)):
            denied = pairctl(env, *action)
            require(denied.get("ok") is False and denied.get("code") == "too-small", (action, denied))
            require(same_frames(frame_snapshot(), limited), f"{action} moved a constrained window")
            limit_results[action[0]] = denied["code"]
        limit_results["restored"] = layout(("restore",), before)
        require(not pairctl(env, "list").get("canRestore"), "unexpected restoration state")
        return {"output": [width, height], "frames": {"before": before, "paired": paired, "restored": restored},
                "listed_reasons": reasons, "refusals": refusals, "while_paired": busy["code"],
                "ratio_sequence": sequence, "minimum_during_pair": limit_results}


def verify_scope(folder):
    with virtual_screen(folder, 1200, 800, outputs=2) as (env, processes):
        ids = start_fixtures(env, processes, folder, ("first", "second", "third"))
        listing = pairctl(env, "list")
        require(all(any(row["id"] == wid and row["eligible"] for row in listing["windows"])
                    for wid in ids.values()), listing)
        bus(env, "/VirtualDesktopManager", "org.kde.KWin.VirtualDesktopManager", "createDesktop", "us", "1", "Other")
        # Test setup only. The two UUIDs below come directly from our private KWin runner.
        setup = folder / "stage-fixtures.js"
        setup.write_text(
            "const byId = id => workspace.windowList().find(w => String(w.internalId) === '{' + id + '}');\n"
            f"const deskWindow = byId({json.dumps(str(uuid.UUID(ids['second'])))});\n"
            f"const outputWindow = byId({json.dumps(str(uuid.UUID(ids['third'])))});\n"
            "deskWindow.desktops = [workspace.desktops.find(d => d.id !== deskWindow.desktops[0].id)];\n"
            "workspace.sendClientToScreen(outputWindow, workspace.screens.find(o => o.name !== outputWindow.output.name));\n",
            encoding="utf-8")
        script_name = "org.marshmallow.pairing.test.scope"
        script = bus(env, "/Scripting", "org.kde.kwin.Scripting", "loadScript", "ss", str(setup), script_name)
        try:
            bus(env, f"/Scripting/Script{script}", "org.kde.kwin.Script", "run")
            original_desktop = listing["desktop"]
            until(lambda: window_info(env, ids["second"])["desktops"], lambda ds: original_desktop not in ds,
                  "fixture on other desktop")
            until(lambda: geometry(env, ids["third"]), lambda frame: frame[0] >= 1200,
                  "fixture on other output")
        finally:
            bus(env, "/Scripting", "org.kde.kwin.Scripting", "unloadScript", "s", script_name)
        bus(env, "/WindowsRunner", "org.kde.krunner1", "Run", "ss", "0_{" + ids["first"] + "}", "")
        frames = {role: geometry(env, wid) for role, wid in ids.items()}
        # Their earlier allowlisted UUIDs are still in the helper, so these exercise live revalidation.
        decisions = {}
        for role, code in (("second", "other-desktop"), ("third", "other-output")):
            rejected = pairctl(env, "pair", ids["first"], ids[role])
            require(rejected.get("code") == code, rejected)
            require(all(geometry(env, wid) == frames[key] for key, wid in ids.items()), (role, frames))
            decisions[role] = code
        rows = {row["id"]: row for row in pairctl(env, "list")["windows"]}
        for role, code in decisions.items():
            row = rows[ids[role]]
            require(not row["eligible"] and row["code"] == code and row["reason"], row)
        ids.update(start_fixtures(env, processes, folder, ("large",)))
        large = ids["large"]
        default = next(row for row in pairctl(env, "list")["windows"] if row["id"] == large)
        require(not default["eligible"] and default["code"] == "too-small", default)
        choices = pairctl(env, "list", "2:1")
        require(choices.get("ok"), choices)
        wide = next(row for row in choices["windows"] if row["id"] == large)
        require(wide["eligible"] and wide["fits"] == [True, False], wide)
        prior = {role: geometry(env, wid) for role, wid in ids.items()}
        command = pairctl(env, "pair", large, ids["first"], "2:1")
        require(command.get("ok") and command["activeIds"] == [large, ids["first"]], command)
        now = {role: geometry(env, wid) for role, wid in ids.items()}
        require(same_frames(now, target_frames(prior, 1200, 800, ("large", "first"), "2:1")), now)
        restored = pairctl(env, "restore")
        require(restored.get("ok") and same_frames({role: geometry(env, wid) for role, wid in ids.items()}, prior),
                restored)
        return {"outputs": 2, "desktops": 2, "frames": frames, "refusals": decisions,
                "wide_only": {"default": default["code"], "2:1_fits": wide["fits"],
                              "before": prior["large"], "paired": now["large"], "restored": geometry(env, large)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path, help="keep logs and measurements in a new directory here")
    args = parser.parse_args()
    with ExitStack() as stack:
        if args.results_dir:
            args.results_dir.mkdir(parents=True, exist_ok=True)
            root = Path(tempfile.mkdtemp(prefix="run-", dir=args.results_dir.resolve()))
            print(f"Logs: {root}", file=sys.stderr)
        else:
            root = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="mm-pair-check-")))
        results = {"layouts": []}
        for name, width, height in (("landscape", 1200, 800), ("portrait", 800, 1200),
                                    ("odd-landscape", 1201, 801), ("odd-portrait", 801, 1201)):
            results["layouts"].append(verify_screen(root / name, width, height))
            (root / "measurements.json").write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n",
                                                    encoding="utf-8")
        results["scope"] = verify_scope(root / "scope")
        (root / "measurements.json").write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n",
                                                encoding="utf-8")
        print(json.dumps(results, ensure_ascii=False))


if __name__ == "__main__":
    main()
