#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Paired real MediaSeekBar fixture: actual QML grabs, no physical GPU claim."""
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

from PySide6.QtCore import QPoint, QUrl, Qt, qVersion
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from sugar_evidence import EvidenceWarnings, render_scene
from render_sugar_skin import capture, distribution

SCENE = '''
import QtQuick
import "__SHELL_URI__" as Shell
Rectangle {
    id: root
    width: 720; height: 360
    property bool night: false
    readonly property bool editing: seek.editing
    readonly property bool previewActive: seek.previewActive
    readonly property real previewPosition: seek.previewPosition
    readonly property real observedPosition: player.position
    property int writes: 0
    function reset() { player.position = 120; }
    color: fixtureTheme.paper
    Shell.Config {
        id: fixtureTheme
        Component.onCompleted: applyOptions(normalized({
            appearanceMode: root.night ? "dark" : "light",
            material: "milk", animationsEnabled: true, reducedMotion: false,
            motionStrength: 1, motionDistance: 12, graphicsQuality: "balanced",
            glossStrength: 60, textureStrength: 45
        }))
    }
    QtObject {
        id: player
        property bool canSetPosition: true
        property real duration: 240
        property real position: 120
        property string trackKey: "fixture-track"
        function seekTo(seconds, key) {
            if (key === trackKey) { position = seconds; root.writes++; }
        }
    }
    Text {
        x: 36; y: 25
        text: "MEDIA / SCRUB STUDY"
        color: fixtureTheme.berry; font.pixelSize: 15
    }
    Text {
        x: 36; y: 60
        text: "재생 위치 탐색"
        color: fixtureTheme.ink; font.pixelSize: 28
        font.family: fixtureTheme.fontFamily
    }
    Rectangle {
        x: 90; y: 120; width: 540; height: 144
        radius: 24; color: fixtureTheme.card
        Shell.MediaSeekBar {
            id: seek
            x: 30; y: 34; width: 480
            theme: fixtureTheme; media: player
        }
    }
}
'''
START = QPoint(360, 178)
DESTINATIONS = {"backward": QPoint(228, 178), "forward": QPoint(492, 178)}


def press(view):
    QTest.mousePress(view, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, START, 0)
    if not view.rootObject().property("editing"):
        raise RuntimeError("press did not enter the production edit")


def move(view, point, expected):
    QTest.mouseMove(view, point, 0)
    root = view.rootObject()
    if (not root.property("previewActive")
            or abs(root.property("previewPosition") - expected) > 2):
        raise RuntimeError("drag did not reach the expected preview position")


def release(view, point, expected, cancel=False):
    root = view.rootObject()
    before = root.property("writes")
    if cancel:
        QTest.keyClick(view, Qt.Key.Key_Escape)
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton,
                       Qt.KeyboardModifier.NoModifier, point, 0)
    if (root.property("editing") or root.property("previewActive")
            or root.property("writes") != before + (0 if cancel else 1)
            or abs(root.property("observedPosition") - (120 if cancel else expected)) > 2):
        raise RuntimeError("release/cancel violated the seek contract")


def reset(view):
    view.rootObject().reset()
    QTest.qWait(450)


def visual_pass(view, output, work):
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

    reset(view)
    capture(view, output / "rest.png")
    for name, point in DESTINATIONS.items():
        reset(view)
        press(view)
        for step in range(1, 9):
            x = round(START.x() + (point.x() - START.x()) * step / 8)
            QTest.mouseMove(view, QPoint(x, START.y()), 0)
            QTest.qWait(40)
            frame()
        expected = 48 if name == "backward" else 192
        move(view, point, expected)
        capture(view, output / f"{name}-preview.png")
        release(view, point, expected, cancel=name == "backward")
        for _ in range(10):
            QTest.qWait(40)
            frame()
        capture(view, output / f"{name}-settled.png")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-framerate", "25", "-i", str(frames / "%05d.png"),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    str(output / "scrub.mp4")], check=True)
    (output / "capture-times.json").write_text(json.dumps({
        "capture_elapsed_ms": stamps, "video_fps": 25,
        "note": "Actual QML grabs; playback sampling and capture overhead are not frame time."
    }, indent=2) + "\n", encoding="utf-8")


def timing_pass(view):
    swaps, intervals, inputs, trials = [], [], [], []
    def callback():
        swaps.append(time.monotonic_ns())
    view.frameSwapped.connect(callback, Qt.ConnectionType.DirectConnection)
    try:
        for _ in range(6):
            for name, point in DESTINATIONS.items():
                expected = 48 if name == "backward" else 192
                reset(view)
                swaps.clear()
                start = time.monotonic_ns()
                press(view)
                inputs.append((time.monotonic_ns() - start) / 1e6)
                QTest.qWait(80)
                for step in range(1, 9):
                    x = round(START.x() + (point.x() - START.x()) * step / 8)
                    QTest.mouseMove(view, QPoint(x, START.y()), 0)
                    QTest.qWait(16)
                move(view, point, expected)
                drag_swaps = list(swaps)
                swaps.clear()
                release(view, point, expected, cancel=name == "backward")
                QTest.qWait(450)
                release_swaps = list(swaps)
                for phase, sample in (("drag", drag_swaps), ("release", release_swaps)):
                    delta = [(b-a)/1e6 for a,b in zip(sample,sample[1:]) if b>a]
                    intervals.extend(delta)
                    trials.append({"direction": name, "phase": phase,
                                   "frame_swaps": len(sample), "intervals_ms": delta})
    finally:
        view.frameSwapped.disconnect(callback)
    return {"qt": qVersion(), "platform": os.environ.get("QT_QPA_PLATFORM"),
            "backend_requested": os.environ.get("QT_QUICK_BACKEND"),
            "input_dispatch_and_editing_readback": distribution(inputs),
            "frame_swapped_intervals": distribution(intervals),
            "frame_samples_complete": all(t["frame_swaps"] >= 2 for t in trials),
            "trials": trials,
            "limitations": "Offscreen fixture, dispatch+readback and frameSwapped intervals, not GPU render time or input-to-photon. Drag pacing is synthetic; capture pass excluded."}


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
        with tempfile.TemporaryDirectory(prefix="mm-ribbon-") as directory:
            work = Path(directory)
            imports = prepare_imports(work / "imports")
            source = work / "MediaStudy.qml"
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
