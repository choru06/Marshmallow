#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Actual Qt paired evidence for shared selection, habit, calendar and battery."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")
from PySide6.QtCore import QPoint, QPointF, QUrl, Qt, qVersion
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickItem, QQuickView
from PySide6.QtTest import QTest
from sugar_evidence import EvidenceWarnings, render_scene
from render_sugar_skin import capture, distribution

SCENE = '''
import QtQuick
import "__SHELL_URI__" as Shell

Rectangle {
    id: root
    width: 960; height: 680
    property bool night: false
    property int chosenCalls: 0
    readonly property string selection: segment.current
    readonly property int habitDraft: habit.count
    readonly property int habitSaved: fixtureTheme.habitCount
    readonly property int habitSavedGoal: fixtureTheme.habitGoal
    readonly property int habitDraftGoal: habit.goal
    readonly property real habitCommittedRatio: habit.confirmedProgress
    readonly property real habitDraftRatio: habit.progress
    function draftHabitGoal(goal) {
        fixtureTheme.pendingOptions = Object.assign({}, fixtureTheme.editingOptions, {habitGoal: goal});
    }
    readonly property string calendarSelected: calendar.selectedIso
    property int batteryPhase: 0
    color: fixtureTheme.paper
    function resetHabit() {
        fixtureTheme.pendingOptions = null;
        fixtureTheme.queuedOptions = null;
        fixtureTheme.applyOptions({habitCount: 1, habitGoal: 4});
    }
    function setup() {
        fixtureTheme.settingsLoaded = true;
        fixtureTheme.settingsWritable = true;
        resetHabit();
        fixtureTheme.applyOptions({ddayDate: "2026-12-09", ddayTitle: "목표일"});
    }
    function setAccessibility(contrast, reduced) {
        fixtureTheme.highContrast = contrast;
        fixtureTheme.reduceTransparency = reduced;
    }
    function selectTomorrow() { calendar.select(calendar.dateAtNoon(2026, 11, 10), false); }
    Shell.Config {
        id: fixtureTheme
        Component.onCompleted: applyOptions(normalized({
            appearanceMode: root.night ? "dark" : "light",
            material: "milk", animationsEnabled: true, reducedMotion: false,
            motionStrength: 1, motionDistance: 12, graphicsQuality: "balanced",
            glossStrength: 60, textureStrength: 45, habitCount: 1,
            habitGoal: 4, habitTitle: "물 마시기", ddayDate: "2026-12-09"
        }))
    }
    Text {
        x: 32; y: 22
        text: "SELECTION / HABITS / CALENDAR / BATTERY"
        color: fixtureTheme.berry; font.pixelSize: 15
    }
    Rectangle {
        x: 32; y: 65; width: 420; height: 110
        radius: 24; color: fixtureTheme.card
        Text { x: 16; y: 12; text: "화면 모드"; font.pixelSize: 15; color: fixtureTheme.ink }
        Shell.Segmented {
            id: segment
            x: 16; y: 43; width: 388; height: 48
            theme: fixtureTheme
            options: [["light","낮"],["dark","밤"],["system","시스템"]]
            current: "light"
            onChosen: value => { current = value; root.chosenCalls++; }
        }
    }
    Rectangle {
        x: 32; y: 190; width: 420; height: 190
        radius: 24; color: fixtureTheme.card
        Shell.HabitWidget {
            id: habit
            x: 18; y: 18; width: 384
            theme: fixtureTheme
        }
    }
    Rectangle {
        x: 32; y: 395; width: 420; height: 118
        radius: 24; color: fixtureTheme.card
        Text { x: 18; y: 15; text: "배터리 상태"; font.pixelSize: 15; color: fixtureTheme.ink }
        Shell.BatteryIndicator {
            x: 18; y: 50; width: 78; height: 54
            theme: fixtureTheme
            reading: root.batteryPhase === 0
                ? ({present:true,plugged:false,percent:80,state:"discharging",remainingSeconds:600})
                : root.batteryPhase === 1
                ? ({present:true,plugged:false,percent:50,state:"discharging",remainingSeconds:180})
                : ({present:true,plugged:true,percent:50,state:"pending-charge"})
        }
        Text {
            x: 112; y: 62
            text: ["주의 · 80%", "위급 · 50%", "전원 연결 · 50%"][root.batteryPhase]
            color: fixtureTheme.ink; font.pixelSize: 17
        }
    }
    Rectangle {
        x: 472; y: 65; width: 456; height: 580
        radius: 24; color: fixtureTheme.card
        Shell.CalendarWidget {
            id: calendar
            x: 16; y: 14; width: 424
            theme: fixtureTheme
            today: new Date(2026, 11, 9, 12)
        }
    }
}
'''

CHOICES = {"light": QPoint(113, 132), "dark": QPoint(242, 132),
           "system": QPoint(371, 132)}


def click(view, point):
    QTest.mouseClick(view, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, point, 0)


def choose(view, name):
    root = view.rootObject()
    before = root.property("chosenCalls")
    previous = root.property("selection")
    click(view, CHOICES[name])
    if root.property("selection") != name or root.property("chosenCalls") != before + (name != previous):
        raise RuntimeError("selection did not follow the actual click exactly once")


def habit_click(view, name, expected):
    root = view.rootObject()
    button = root.findChild(QQuickItem, name)
    if button is None or not button.isVisible() or not button.isEnabled():
        raise RuntimeError("habit control unavailable")
    point = button.mapToScene(QPointF(button.width()/2, button.height()/2)).toPoint()
    click(view, point)
    if root.property("habitDraft") != expected or root.property("habitSaved") != 1:
        raise RuntimeError("unacknowledged habit write must remain distinct from saved count")


def timing_pass(view):
    swaps, intervals, inputs, trials = [], [], [], []
    def callback():
        swaps.append(time.monotonic_ns())
    view.frameSwapped.connect(callback, Qt.ConnectionType.DirectConnection)
    try:
        for name in ("system", "light", "dark", "system", "dark", "light") * 3:
            QTest.qWait(450)
            swaps.clear()
            start = time.monotonic_ns()
            choose(view, name)
            inputs.append((time.monotonic_ns() - start) / 1e6)
            QTest.qWait(480)
            delta = [(b-a)/1e6 for a,b in zip(swaps,swaps[1:]) if b>a]
            intervals.extend(delta)
            trials.append({"selection": name, "frame_swaps": len(swaps), "intervals_ms": delta})
    finally:
        view.frameSwapped.disconnect(callback)
    return {"qt": qVersion(), "platform": os.environ.get("QT_QPA_PLATFORM"),
            "backend_requested": os.environ.get("QT_QUICK_BACKEND"),
            "input_dispatch_and_choice_readback": distribution(inputs),
            "frame_swapped_intervals": distribution(intervals),
            "frame_samples_complete": all(t["frame_swaps"] >= 2 for t in trials),
            "trials": trials,
            "limitations": "Software offscreen QML, synthetic settings/battery; no GPU render time, device latency, or physical input-to-photon."}


def visual_pass(view, output, work):
    root = view.rootObject()
    frames = work / "frames"
    frames.mkdir()
    index = 0
    stamps = []
    start = time.monotonic_ns()
    def frame():
        nonlocal index
        capture(view, frames / f"{index:05d}.png")
        stamps.append(round((time.monotonic_ns() - start) / 1e6, 3))
        index += 1
    QTest.qWait(450)
    capture(view, output / "rest.png")
    for choice in ("system", "light", "dark"):
        choose(view, choice)
        for _ in range(12):
            QTest.qWait(40)
            frame()
        capture(view, output / f"selection-{choice}.png")
    habit_click(view, "widgetHabitPlus", 2)
    QTest.qWait(100)
    capture(view, output / "habit-increase.png")
    habit_click(view, "widgetHabitMinus", 1)
    habit_click(view, "widgetHabitMinus", 0)
    QTest.qWait(100)
    capture(view, output / "habit-decrease.png")
    root.resetHabit()
    QTest.qWait(100)
    capture(view, output / "habit-rollback.png")
    goal_frames = work / "goal-frames"
    goal_frames.mkdir()
    goal_index = 0
    goal_report = []
    for goal, label in ((4, "saved"), (1, "goal-reduced"), (8, "goal-raised"), (4, "rollback")):
        if label == "rollback":
            root.resetHabit()
        else:
            root.draftHabitGoal(goal)
        QTest.qWait(100)
        if root.property("habitSavedGoal") != 4 or root.property("habitDraftGoal") != goal:
            raise RuntimeError("fixture did not preserve committed and draft goal snapshots")
        track = root.findChild(QQuickItem, "widgetHabitProgress")
        solid = root.findChild(QQuickItem, "widgetHabitConfirmedFill")
        pending = root.findChild(QQuickItem, "widgetHabitPendingFill")
        if not all((track, solid, pending)) or track.width() <= 0:
            raise RuntimeError("habit paint geometry is unavailable")
        goal_report.append({"phase": label, "saved_goal": 4, "draft_goal": goal,
                            "saved_ratio": root.property("habitCommittedRatio"),
                            "draft_ratio": root.property("habitDraftRatio"),
                            "solid_fraction": solid.width()/track.width(),
                            "pending_fraction": pending.width()/track.width() if pending.isVisible() else 0})
        capture(view, output / f"habit-{label}.png")
        for _ in range(12):
            QTest.qWait(40)
            capture(view, goal_frames / f"{goal_index:05d}.png")
            goal_index += 1
    (output / "habit-goal-geometry.json").write_text(json.dumps(goal_report, indent=2) + "\n", encoding="utf-8")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-framerate", "25", "-i", str(goal_frames / "%05d.png"),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    str(output / "habit-goal.mp4")], check=True)
    root.selectTomorrow()
    if root.property("calendarSelected") != "2026-12-10":
        raise RuntimeError("calendar selection did not update")
    root.setProperty("batteryPhase", 1)
    QTest.qWait(100)
    capture(view, output / "calendar-and-critical.png")
    root.setProperty("batteryPhase", 2)
    QTest.qWait(100)
    capture(view, output / "external-power.png")
    root.setAccessibility(True, True)
    QTest.qWait(100)
    capture(view, output / "high-contrast.png")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-framerate", "25", "-i", str(frames / "%05d.png"),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    str(output / "selection.mp4")], check=True)
    (output / "capture-times.json").write_text(json.dumps({
        "capture_elapsed_ms": stamps, "video_fps": 25,
        "note": "Actual QML grabs; fixed playback sampling, not frame time."
    }, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    repo = args.repo.resolve()
    output = args.output_dir.resolve()
    sys.path.insert(0, str(repo / "tests"))
    from qml_fixtures import prepare_imports
    app = QGuiApplication(sys.argv[:1])
    for mode in ("light", "dark"):
        dest = output / mode
        dest.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="mm-state-marks-") as directory:
            work = Path(directory)
            imports = prepare_imports(work / "imports")
            source = work / "StateStudy.qml"
            source.write_text(render_scene(SCENE, repo / "companion-shell"), encoding="utf-8")
            view = QQuickView()
            warnings = EvidenceWarnings()
            view.engine().warnings.connect(warnings.collect)
            view.engine().addImportPath(str(imports))
            view.setInitialProperties({"night": mode == "dark"})
            view.setSource(QUrl.fromLocalFile(str(source)))
            if view.status() != QQuickView.Status.Ready:
                raise RuntimeError("\n".join(e.toString() for e in view.errors()))
            view.show()
            QTest.qWait(700)
            view.rootObject().setup()
            QTest.qWait(700)
            warnings.verify(dest, "ready")
            report = timing_pass(view)
            report["source_commit"] = subprocess.check_output(
                ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
            report["appearance"] = mode
            (dest / "timing.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            try:
                visual_pass(view, dest, work)
            finally:
                warnings.verify(dest, "captured")
            view.close()
            view.deleteLater()
            app.processEvents()
            print(f"{mode}: {report['frame_swapped_intervals']['samples']} frame intervals", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
