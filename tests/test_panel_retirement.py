#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""One private Wayland login: unplug, surviving panel, same editor and reconnect."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import patch

import recovery_login
import test_output_panel as panel
from folder_nested import ROOT
from recovery_editor import EDITOR_ID, editor
from recovery_loss import check_pair, ipc, ready, run_required


def build(work, target):
    # No runtime flags in a shipped binary. Instrument only a scratch tree,
    # pin that build to this private directory and reuse the locked crates.
    source = ROOT / "compositor"
    copy = work / "fixture/compositor"
    shutil.copytree(source / "src", copy / "src")
    shutil.copyfile(source / "Cargo.lock", copy / "Cargo.lock")
    for name in ("data", "protocols"):
        (copy.parent / name).symlink_to(ROOT / name)
    shutil.copyfile(Path(__file__).with_name("panel_retirement.rs"), copy / "src/panel_retirement.rs")

    shutil.copyfile(source / "Cargo.toml", copy / "Cargo.toml")

    def inject(file, before, after):
        text = (copy / file).read_text()
        if text.count(before) != 1:
            raise AssertionError("test build anchor changed")
        (copy / file).write_text(text.replace(before, after))

    inject("Cargo.toml", '[[bin]]\nname = "marshmallow-compositor"', '[[bin]]\nname = "mm-panel-test"')
    run = 'fn run(options: Options) -> Result<(), Box<dyn std::error::Error>> {'
    inject("src/main.rs", run, "mod panel_retirement;\n" + run + "\n    panel_retirement::guard();")
    inject("src/main.rs", "    state.start_ipc();",
           "    state.start_ipc();\n    panel_retirement::attach(&mut state)?;")
    subprocess.run(["cargo", "build", "--locked", "--offline", "--manifest-path", copy / "Cargo.toml",
                    "--bin", "mm-panel-test", "--target-dir", target],
                   env=dict(os.environ, MM_PANEL_TEST_WORK=str(work)), check=True, timeout=150)
    return target / "debug/mm-panel-test"


def stage(work, paths, configured):
    binary = build(work, ROOT / "compositor/target")
    return panel.stage(work, {**paths, "marshmallow-compositor": binary}, configured, output="HEADLESS-1")


def outputs(session, count):
    reply = session.msg("outputs")
    rows = reply["outputs"]
    if reply["ok"] is not True or len(rows) != count or count not in (1, 2):
        raise AssertionError("unexpected output count")
    width, height = rows[0]["width"], rows[0]["height"]
    if type(width) is not int or type(height) is not int or min(width, height) <= 0:
        raise AssertionError("invalid primary dimensions")
    screens = []
    for index, row in enumerate(rows):
        screen = dict(name=f"HEADLESS-{index+1}", x=index * width, y=0, width=width, height=height)
        if (not dict(screen, make="Marshmallow", model="Headless", scale=1).items() <= row.items()
                or row["primary"] is not (index == 0)):
            raise AssertionError("expected matching CPU-headless outputs")
        screens.append(screen)
    return screens


def shell_screens(session, screens, index, *, phase=None):
    # Read both live per-screen handlers. The survivor must positively report
    # a one-screen Qt list; a timeout talking to the missing panel proves nothing.
    def mismatch(reason):
        if phase is not None:
            raise AssertionError(f"{phase}: {reason}")
        return False

    for screen in screens:
        name = screen["name"]
        reply = ipc(session, "panelScreens", target=f"dock-{name}")
        if not reply:
            return mismatch("missing panelScreens reply")
        owner, rows, windows = json.loads(reply)
        if owner != name:
            return mismatch("wrong panel owner")
        if sorted(rows, key=lambda row: row["name"]) != screens:
            return mismatch("Qt screen roster changed")
        if windows != [[EDITOR_ID, screens[index]["name"]]]:
            return mismatch("editor row or destination changed")
    return True


def observe(session, pair, draft, count, index):
    check_pair(session, pair)
    screens = outputs(session, count)
    session.wait("matching screens on live panels", lambda: shell_screens(session, screens, index))
    reply = session.msg("windows")
    row, = reply["windows"]
    screen = screens[index]
    if (reply["ok"] is not True or draft.proc.poll() is not None or row["app_id"] != EDITOR_ID
            or not row["title"].startswith(f"Draft/{draft.proc.pid}/{draft.edits}/")
            or row["minimized"] is not False or row["scratchpad"] is not False
            or not (screen["x"] <= row["x"] < row["x"] + row["width"] <= screen["x"] + screen["width"]
                    and 0 <= row["y"] < row["y"] + row["height"] <= screen["height"])):
        raise AssertionError("original edited window is not on the expected output")
    return screens


def advance(session, pair, step, coords=()):
    # Atomic gate, not a command socket. A lost acknowledgment never replays
    # input. The staged binary consumes each numbered file at most once.
    check_pair(session, pair)
    work, env = session.work, session.env
    if (session.display is not None or env.get("WAYLAND_DISPLAY") != "mm-recovery"
            or env.get("XDG_RUNTIME_DIR") != str(work / "runtime")
            or env.get("DBUS_SESSION_BUS_ADDRESS") != f"unix:path={work}/bus"
            or any(key in env for key in ("DISPLAY", "XAUTHORITY", "WAYLAND_SOCKET"))):
        raise AssertionError("not the private headless session")
    gate = work / f"panel-{step}"
    ack = gate.with_suffix(".done")
    if gate.exists() or ack.exists():
        raise AssertionError("test phase already requested")
    temp = gate.with_suffix(".part")
    with temp.open("x") as stream:
        stream.write(" ".join(map(str, coords)))
    temp.rename(gate)
    session.wait(f"one-shot panel phase {step}", ack.is_file, timeout=5)
    check_pair(session, pair)


def click(session, pair, step, screens):
    label = ("lead", "editor card")[step]
    previous = None

    def settled():
        # The sheet and its delegate settle separately. Require consecutive
        # matching card measurements inside the original read-only wait.
        # A stale lead or a missing reply breaks the sequence.
        nonlocal previous
        sample = panel.point(ipc(session, "panelProbe", target="dock-HEADLESS-1"), step, waiting=True)
        stable = sample == previous
        previous = sample
        return sample if step == 0 or stable else None

    target = session.wait(f"measured surviving {label}", settled)
    width, height, x, y = target
    if (len(screens) != 1 or (width, height) != (screens[0]["width"], screens[0]["height"])
            or outputs(session, 1) != screens):
        raise AssertionError("survivor changed before motion")
    shell_screens(session, screens, 0, phase=f"{label} before motion")
    move = 4 + 2 * step
    advance(session, pair, move, (x, y))
    # No retries or retargeting after motion. Report only fixed reasons, not
    # raw IPC payloads or window details, if the single click must be refused.
    phase = f"{label} before click"
    if outputs(session, 1) != screens:
        raise AssertionError(f"{phase}: compositor geometry changed")
    shell_screens(session, screens, 0, phase=phase)
    reply = ipc(session, "panelProbe", target="dock-HEADLESS-1")
    if reply is None:
        raise AssertionError(f"{phase}: missing panelProbe reply")
    if reply == "waiting":
        raise AssertionError(f"{phase}: panel no longer ready")
    if panel.point(reply, step) != target:
        raise AssertionError(f"{phase}: measured point changed")
    advance(session, pair, move + 1, (x, y))


if __name__ == "__main__":
    class PanelRetirementTests(unittest.TestCase):
        def test_surviving_panel_recovers_same_unsaved_editor(self):
            with patch.object(recovery_login, "prepare", stage), recovery_login.login(headless=True) as session:
                pair = ready(session)
                with editor(session) as draft:
                    initial = observe(session, pair, draft, 1, 0)
                    advance(session, pair, 1)
                    observe(session, pair, draft, 2, 0)
                    advance(session, pair, 2)
                    both = observe(session, pair, draft, 2, 1)
                    advance(session, pair, 3)
                    self.assertEqual(observe(session, pair, draft, 1, 0), initial)
                    click(session, pair, 0, initial)
                    click(session, pair, 1, initial)
                    session.wait("positive surviving panel activation and closed windows page",
                                 lambda: ipc(session, "panelProbe", target="dock-HEADLESS-1") == "activated")
                    draft.verify()
                    self.assertEqual(observe(session, pair, draft, 1, 0), initial)
                    advance(session, pair, 8)
                    self.assertEqual(observe(session, pair, draft, 2, 1), both)
                    check_pair(session, pair)
            print("PASS headless retirement: surviving panel activated original draft, new edit, fresh second output",
                  flush=True)

    run_required(PanelRetirementTests)
