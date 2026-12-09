#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Paired actual QML grip, timer and theme-card evidence, not GPU latency."""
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
import "__SHELL_URI__/ThemeCatalog.js" as Catalog

Rectangle {
    id: root
    width: 900; height: 660
    color: fixtureTheme.paper
    property bool night: false
    property int dismissals: 0
    property bool selected: false
    property bool favorited: false
    readonly property bool tracking: grip.gesture.tracking
    readonly property bool dragging: grip.gesture.active
    readonly property bool waiting: grip.gesture.awaitingHold
    readonly property int candidate: grip.gesture.releaseCandidate
    function setHoldDuration(ms) { grip.gesture.holdDuration = ms; }
    readonly property bool timerExpanded: island.expanded
    readonly property real gripReveal: grip.hintReveal
    function configureConstrainedGrip(direction) {
        fixtureTheme.textScale = 2.5;
        grip.direction = direction;
        grip.height = grip.implicitHeight - 15;
    }
    function resetGrip() {
        fixtureTheme.textScale = 1;
        grip.height = 48;
        grip.direction = 1;
    }
    function cancelGrip() { grip.gesture.cancel(); }
    function openTimer() { island.expand(); island.pinned = true; }
    function setProgress(value) {
        fixtureTimer.progress = value;
        fixtureTimer.remaining = Math.round(fixtureTimer.total * (1 - value));
    }
    Shell.Config {
        id: fixtureTheme
        Component.onCompleted: applyOptions(normalized({
            appearanceMode: root.night ? "dark" : "light",
            material: "milk", animationsEnabled: true, reducedMotion: false,
            motionStrength: 1, motionDistance: 12, graphicsQuality: "balanced",
            glossStrength: 60, textureStrength: 45, islandAutoCollapseSeconds: 0
        }))
    }
    Text {
        x: 32; y: 25; text: "SHEET / TIMER / THEME"
        color: fixtureTheme.berry; font.pixelSize: 15
    }
    Rectangle {
        x: 32; y: 65; width: 360; height: 232
        radius: 24; color: fixtureTheme.card
        Text {
            x: 20; y: 16; text: "시트 손잡이"
            color: fixtureTheme.ink; font.family: fixtureTheme.fontFamily; font.pixelSize: 18
        }
        Shell.SheetHandle {
            id: grip
            objectName: "evidenceGrip"
            x: 92; y: 58; width: 176; height: 48
            direction: 1; theme: fixtureTheme
            onDismissed: root.dismissals++
        }
    }
    Shell.ThemeRecipeCard {
        id: recipe
        x: 32; y: 315; width: 260; height: 180
        theme: fixtureTheme
        recipe: Catalog.recipes.find(entry => entry.id === "custard-pudding")
        chosen: root.selected
        favorite: root.favorited
        onClicked: root.selected = true
        onFavoriteRequested: root.favorited = !root.favorited
    }
    QtObject {
        id: fixtureTimer
        property bool running: true
        property bool paused: false
        property bool finished: false
        property bool focus: false
        property bool rest: false
        property bool lastWasFocus: false
        property bool lastWasRest: false
        property bool canRepeat: false
        property bool canResetPaused: false
        property bool canSubtractMinute: true
        property int total: 300
        property int remaining: 150
        property real progress: 0.5
        function add(minutes) {}
        function subtractMinute() {}
        function togglePause() {}
        function cancel() {}
    }
    Shell.Island {
        id: island
        x: 480; y: 65
        availableWidth: 360; availableHeight: 560
        theme: fixtureTheme; timer: fixtureTimer
    }
}
'''

START = QPoint(212, 147)
END = QPoint(212, 267)
RECIPE = QPoint(160, 380)
FAVORITE = QPoint(260, 467)


def press(view):
    QTest.mousePress(view, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, START, 0)
    if not view.rootObject().property("tracking"):
        raise RuntimeError("press did not reach the production gesture")


def drag(view, frames=None, delay=20):
    for step in range(1, 9):
        QTest.mouseMove(view, QPoint(START.x(), START.y() + 15 * step), 0)
        QTest.qWait(delay)
        if frames is not None:
            frames()
    root = view.rootObject()
    if not root.property("dragging") or root.property("candidate") == 0:
        raise RuntimeError("expected a live release-to-close candidate")


def release(view):
    root = view.rootObject()
    before = root.property("dismissals")
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton,
                       Qt.KeyboardModifier.NoModifier, END, 0)
    if root.property("dismissals") != before + 1 or root.property("dragging"):
        raise RuntimeError("one released gesture must request exactly one dismissal")


def timing_pass(view):
    swaps, intervals, inputs, trials = [], [], [], []
    def callback():
        swaps.append(time.monotonic_ns())
    view.frameSwapped.connect(callback, Qt.ConnectionType.DirectConnection)
    try:
        for _ in range(12):
            QTest.qWait(450)
            swaps.clear()
            started = time.monotonic_ns()
            press(view)
            inputs.append((time.monotonic_ns() - started) / 1e6)
            drag(view, delay=16)
            drag_swaps = list(swaps)
            swaps.clear()
            release(view)
            QTest.qWait(450)
            release_swaps = list(swaps)
            for phase, sample in (("drag", drag_swaps), ("release", release_swaps)):
                delta = [(b-a)/1e6 for a,b in zip(sample,sample[1:]) if b>a]
                intervals.extend(delta)
                trials.append({"phase": phase, "frame_swaps": len(sample),
                               "intervals_ms": delta})
    finally:
        view.frameSwapped.disconnect(callback)
    return {"qt": qVersion(), "platform": os.environ.get("QT_QPA_PLATFORM"),
            "backend_requested": os.environ.get("QT_QUICK_BACKEND"),
            "input_dispatch_and_tracking_readback": distribution(inputs),
            "frame_swapped_intervals": distribution(intervals),
            "frame_samples_complete": all(t["frame_swaps"] >= 2 for t in trials),
            "trials": trials,
            "limitations": "Synthetic offscreen input and frameSwapped intervals; no image captures in timing pass. Not GPU render time or input-to-photon."}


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
    press(view)
    drag(view, frames=frame, delay=40)
    capture(view, output / "grip-ready.png")
    release(view)
    for _ in range(12):
        QTest.qWait(40)
        frame()
    # Identical baseline/candidate input: hold confirmation is an existing
    # recognizer feature. Capture the actual waiting and ready transitions.
    root.setHoldDuration(350)
    press(view)
    for step in range(1, 9):
        QTest.mouseMove(view, QPoint(START.x(), START.y() + 15 * step), 0)
        QTest.qWait(10)
    if not root.property("waiting") or root.property("candidate") != 0:
        raise RuntimeError("expected a real waiting hold state")
    capture(view, output / "grip-hold-waiting.png")
    QTest.qWait(400)
    if root.property("waiting") or root.property("candidate") == 0:
        raise RuntimeError("expected a real ready hold state")
    capture(view, output / "grip-hold-ready.png")
    release(view)
    root.setHoldDuration(0)
    QTest.qWait(450)
    QTest.mouseClick(view, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, RECIPE, 0)
    if not root.property("selected"):
        raise RuntimeError("recipe card did not receive selection")
    QTest.qWait(450)
    capture(view, output / "recipe-selected.png")
    QTest.mouseClick(view, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, FAVORITE, 0)
    if not root.property("favorited") or not root.property("selected"):
        raise RuntimeError("favorite must preserve the recipe selection")
    QTest.qWait(450)
    capture(view, output / "recipe-favorited.png")
    for label, fraction in (("zero", 0), ("half", .5), ("full", 1)):
        root.setProgress(fraction)
        QTest.qWait(100)
        capture(view, output / f"timer-{label}.png")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-framerate", "25", "-i", str(frames / "%05d.png"),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    str(output / "grip.mp4")], check=True)
    (output / "capture-times.json").write_text(json.dumps({
        "capture_elapsed_ms": stamps, "video_fps": 25,
        "note": "Real QML grabWindow images, fixed playback sampling; capture overhead is not frame time."
    }, indent=2) + "\n", encoding="utf-8")


def constrained_recovery(view, output, work):
    """Actual grip with a measured wrapped hint; sample the cancellation boundary."""
    root = view.rootObject()
    handle = root.findChild(QQuickItem, "evidenceGrip")
    bar = root.findChild(QQuickItem, "sheetGrip")
    if handle is None or bar is None:
        raise RuntimeError("missing production grip")
    def pose():
        return {"x":bar.x(),"y":bar.y(),"width":bar.width(),"height":bar.height(),
                "hint_reveal":root.property("gripReveal")}
    directory = work / "constrained-frames"
    directory.mkdir()
    samples = []
    origin = time.monotonic_ns()
    def frame():
        samples.append({"elapsed_ms":(time.monotonic_ns()-origin)/1e6, **pose()})
        capture(view,directory/f"{len(samples)-1:05d}.png")
    comparisons = []
    for direction in (1,-1):
        root.configureConstrainedGrip(direction)
        QTest.qWait(150)
        point = handle.mapToScene(QPointF(handle.width()/2,handle.height()/2)).toPoint()
        end = QPoint(point.x(),point.y()+direction*60)
        QTest.mousePress(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point,0)
        for step in range(1,5):
            QTest.mouseMove(view,QPoint(point.x(),point.y()+direction*15*step),0)
            QTest.qWait(20)
        if not root.property("dragging") or bar.height()>2.01:
            raise RuntimeError("fixture did not exercise the constrained active band")
        frame()
        before = pose()
        root.cancelGrip()
        after = pose()
        comparisons.append({"direction":direction,"held":before,"cancelled":after,
                            "instant_delta":{key:after[key]-before[key] for key in ("x","y","width","height")}})
        QTest.mouseRelease(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,end,0)
        frame()
        capture(view,output/f"constrained-{direction}-cancelled.png")
        for _ in range(15):
            QTest.qWait(40)
            frame()
    root.resetGrip()
    subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-y",
                    "-framerate","25","-i",str(directory/"%05d.png"),"-c:v","libx264",
                    "-pix_fmt","yuv420p",str(output/"constrained-recovery.mp4")],check=True)
    (output/"constrained-geometry.json").write_text(json.dumps({
        "boundary":comparisons,"capture_samples":samples,
        "note":"Actual QML geometry; image capture is not performance timing."
    },indent=2)+"\n",encoding="utf-8")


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
        with tempfile.TemporaryDirectory(prefix="mm-detents-") as directory:
            work = Path(directory)
            imports = prepare_imports(work / "imports")
            source = work / "DetentStudy.qml"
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
            view.rootObject().openTimer()
            QTest.qWait(700)
            if not view.rootObject().property("timerExpanded"):
                raise RuntimeError("timer must be expanded")
            warnings.verify(dest, "ready")
            report = timing_pass(view)
            report["source_commit"] = subprocess.check_output(
                ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
            report["appearance"] = mode
            (dest / "timing.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            try:
                visual_pass(view, dest, work)
                constrained_recovery(view, dest, work)
            finally:
                warnings.verify(dest, "captured")
            view.close()
            view.deleteLater()
            app.processEvents()
            print(f"{mode}: {report['frame_swapped_intervals']['samples']} frame intervals", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
