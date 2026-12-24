#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Single-screen control for the separate native connector test, not a hotplug."""
import json
from pathlib import Path
import re
import unittest
from unittest.mock import patch

import recovery_login
from folder_nested import prepare
from recovery_editor import EDITOR_ID, editor
from recovery_loss import check_pair, ipc, ready, run_required


# Observe only the staged real shell. The hook cannot click, open, close or
# activate anything. Require both the button signal and the daemon's result;
# dismissing a backdrop and accidentally returning focus must not pass.
WITNESS = """
    property int panelClicks: 0
    property int activationReceipts: 0
    Connections {
        target: leadButton
        function onClicked() { scene.panelClicks++; }
    }
    Connections {
        target: scene.standaloneMonitor ? scene.taskMonitor : null
        function onActionFinished(owner, verb, ok, message) {
            if (owner === scene && verb === "activate")
                scene.activationReceipts = ok ? scene.activationReceipts + 1 : -1;
        }
    }
"""
PROBE = """
        function panelScreens(): string {
            return JSON.stringify([scene.targetScreen.name, scene.standaloneScreens,
                                   scene.windows.map(row => [row.appId, row.output])]);
        }
        function panelProbe(): string {
            if (!scene.standaloneMonitor || scene.targetScreen.name !== "winit") return "waiting";
            if (scene.activationReceipts === 1 && scene.panelClicks === 1 && scene.page === "")
                return "activated";
            if (scene.windows.length !== 1 || scene.windows[0].appId !== "EDITOR_ID"
                    || scene.activationReceipts !== 0) return "waiting";
            let point;
            if (scene.page === "" && scene.panelClicks === 0 && lead.visible && leadButton.enabled
                    && leadBody.visible && (!scene.startupReveal || scene.startupReveal.finished)) {
                const r = scene.chipSourceGeometry("lead").rect;
                point = Qt.point(r.x + r.width / 2, r.y + r.height / 2);
            } else {
                const view = scene.sheetItem;
                if (scene.page !== "windows" || scene.panelClicks !== 1 || !view?.pageReady
                        || view.shown !== "windows" || view.presentationAnimating || !view.settled)
                    return "waiting";
                const row = view.findNamed(view, "windowActivate-" + scene.windows[0].id);
                // Windows.qml queues settleArrival with Qt.callLater. A new
                // delegate is not animating yet during that first layout.
                if (!row || !row.visible || !row.enabled || !view.pageContains(row)
                        || row.width <= 0 || row.height <= 0 || row.parent?.layoutReady !== true
                        || row.parent.entrancePending !== false || row.parent.animating !== false)
                    return "waiting";
                point = row.mapToItem(null, row.width / 2, row.height / 2);
            }
            return JSON.stringify([scene.panelClicks, scene.targetScreen.width, scene.targetScreen.height,
                                   Math.floor(point.x), Math.floor(point.y)]);
        }
""".replace("EDITOR_ID", EDITOR_ID)


def stage(work, paths, configured, *, output="winit"):
    env, config, shell = prepare(work, paths, configured)
    target = shell.with_name("ScreenShell.qml")
    if (target.resolve() != target or not target.is_relative_to(work) or target.stat().st_nlink != 1
            or target.samefile(Path(__file__).resolve().parents[1] / "companion-shell/ScreenShell.qml")):
        raise AssertionError("not a fresh shell copy")
    text = target.read_text()
    anchor = '    IpcHandler {\n        target: "dock-" + scene.targetScreen.name'
    if text.count(anchor) != 1 or "panelProbe(" in text:
        raise AssertionError("ambiguous panel observation hook")
    if output not in ("winit", "HEADLESS-1"):
        raise AssertionError("unexpected panel observation target")
    probe = PROBE.replace('"winit"', json.dumps(output))
    target.write_text(text.replace(anchor, WITNESS + anchor + probe))
    return env, config, shell


def point(reply, step, *, waiting=False):
    if reply in (None, "waiting"):
        return None
    data = json.loads(reply)
    if not isinstance(data, list) or len(data) != 5 or any(type(n) is not int for n in data):
        raise AssertionError("invalid panel coordinates")
    clicks, width, height, x, y = data
    if not (0 <= x < width and 0 <= y < height):
        raise AssertionError("unexpected panel coordinates")
    # The server may not yet have delivered click 1 to the QML lead button.
    # Only the initial read-only wait may keep observing its old geometry.
    if waiting and step == 1 and clicks == 0:
        return None
    if clicks != step:
        raise AssertionError("unexpected panel target")
    return width, height, x, y


def click(session, pair, step):
    def probe(*, waiting=False):
        check_pair(session, pair)
        return point(ipc(session, "panelProbe", target="dock-winit"), step, waiting=waiting)

    target = session.wait(("measured lead chip", "measured editor card")[step],
                          lambda: probe(waiting=True))
    width, height, x, y = target
    output = session.msg("outputs")
    if (output["ok"] is not True or len(output["outputs"]) != 1
            or not dict(name="winit", make="Marshmallow", model="Nested", width=width,
                        height=height, scale=1, primary=True).items() <= output["outputs"][0].items()):
        raise AssertionError("expected one matching unscaled nested output")
    display = session.display
    if display is None or not display._used:
        raise AssertionError("expected a private Xvfb with prior editor input")
    run = display._run
    window = run("search", "--onlyvisible", "--name", r"^Marshmallow compositor \(nested\)$")

    def owned():
        if (not re.fullmatch(r"[1-9][0-9]*", window) or session.compositor.poll() is not None
                or run("getwindowpid", window) != str(session.compositor.pid)
                or run("getwindowfocus") != window):
            raise AssertionError("unexpected nested compositor owner or focus")

    owned()
    geometry = dict(line.split("=", 1) for line in run("getwindowgeometry", "--shell", window).splitlines())
    if (int(geometry["WIDTH"]), int(geometry["HEIGHT"])) != (width, height):
        raise AssertionError("host geometry does not match nested output")
    run("mousemove", "--window", window, str(x), str(y))
    if probe() != target:
        raise AssertionError("panel changed before click")
    location = dict(line.split("=", 1) for line in run("getmouselocation", "--shell").splitlines())
    if (location["WINDOW"] != window or int(location["X"]) != int(geometry["X"]) + x
            or int(location["Y"]) != int(geometry["Y"]) + y):
        raise AssertionError("pointer missed the measured nested target")
    owned()
    run("click", "1")  # One shot, never replay a click on a changed page.


if __name__ == "__main__":
    class PanelTests(unittest.TestCase):
        def test_panel_click_activates_same_unsaved_editor(self):
            with patch.object(recovery_login, "prepare", stage), recovery_login.login() as session:
                pair = ready(session)
                with editor(session) as draft:
                    click(session, pair, 0)
                    click(session, pair, 1)
                    session.wait("positive activation and windows page closed",
                                 lambda: ipc(session, "panelProbe", target="dock-winit") == "activated")
                    draft.verify()
                    check_pair(session, pair)
            print("PASS nested panel: pointer opened windows, activated original draft, new edit received",
                  flush=True)

    run_required(PanelTests)
