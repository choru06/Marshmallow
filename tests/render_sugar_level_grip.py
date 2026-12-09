#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Paired real-QML Sugar Level Grip evidence. Fixture rendering, not physical GPU latency.

Run the same script against two clean worktrees with --repo and --output-dir.
PNG/MP4 capture and frame callbacks are deliberately separate passes.
"""
import argparse
import json
import math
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


SCENE = '''
import QtQuick
import "__SHELL_URI__" as Shell
Rectangle {
    id: root
    width: 720; height: 360
    property bool night: false
    property real reported: 50
    property int writes: 0
    readonly property bool levelHeld: bar.held
    readonly property real preview: bar.value
    function reset() { reported = 50; bar.resetTarget(); }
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
    Text {
        x: 36; y: 25
        text: "SUGAR LEVEL GRIP / CONTACT STUDY"
        color: fixtureTheme.berry; font.pixelSize: 15
    }
    Text {
        x: 36; y: 58
        text: "설탕 폼의 장력과 조절"
        color: fixtureTheme.ink; font.pixelSize: 28
        font.family: fixtureTheme.fontFamily
    }
    Rectangle {
        x: 90; y: 120; width: 540; height: 144
        radius: 24; color: fixtureTheme.card
        Shell.LevelBar {
            id: bar
            x: 30; y: 48; width: 480
            theme: fixtureTheme
            label: "음량"; symbol: "speaker"
            level: root.reported
            onSettled: amount => { root.reported = amount; root.writes++ }
        }
    }
}
'''

CONTACTS = {
    "sixty-five": QPoint(432, 192),
    "seventy-five": QPoint(480, 192),
}


def percentile(values, fraction):
    return sorted(values)[max(0, math.ceil(len(values) * fraction) - 1)]


def distribution(values):
    return {
        "samples": len(values),
        **({f"p{p}_ms": round(percentile(values, p / 100), 4)
            for p in (50, 95, 99)} if values else {}),
    }


def press(view, point):
    QTest.mousePress(view, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, point, 0)
    root = view.rootObject()
    expected = (point.x() - 120) / 480 * 100
    if not root.property("levelHeld") or abs(root.property("preview") - expected) > 0.01:
        raise RuntimeError("QTest press did not reach the expected level")


def release(view, point):
    before = view.rootObject().property("writes")
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton,
                       Qt.KeyboardModifier.NoModifier, point, 0)
    root = view.rootObject()
    expected = (point.x() - 120) / 480 * 100
    if (root.property("levelHeld") or root.property("writes") != before + 1
            or abs(root.property("reported") - expected) > 0.01):
        raise RuntimeError("QTest release did not commit exactly one expected level")


def capture(view, output):
    result = view.grabWindow()
    if result.isNull() or not result.save(str(output)):
        raise RuntimeError(f"Could not capture {output}")


def visual_pass(view, output, work):
    """Record actual QML pixels; grabWindow cost is excluded from timing pass."""
    frames = work / "frames"
    frames.mkdir()
    index = 0
    times = []
    origin = time.monotonic_ns()

    def frame():
        nonlocal index
        capture(view, frames / f"{index:05d}.png")
        times.append(round((time.monotonic_ns() - origin) / 1e6, 3))
        index += 1

    view.rootObject().reset()
    QTest.mouseMove(view, QPoint(20, 20), 0)
    QTest.qWait(500)
    capture(view, output / "rest.png")
    frame()
    for name, point in CONTACTS.items():
        view.rootObject().reset()
        QTest.mouseMove(view, QPoint(20, 20), 0)
        QTest.qWait(450)
        press(view, point)
        for _ in range(7):
            QTest.qWait(40)
            frame()
        capture(view, output / f"{name}-pressed.png")
        release(view, point)
        for _ in range(12):
            QTest.qWait(40)
            frame()
    subprocess.run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-framerate", "25", "-i", str(frames / "%05d.png"),
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        str(output / "contacts.mp4")
    ], check=True)
    (output / "capture-times.json").write_text(json.dumps({
        "capture_elapsed_ms": times,
        "video_fps": 25,
        "note": "25fps playback of real QML grabs; capture overhead is not frame time."
    }, indent=2) + "\n", encoding="utf-8")


def timing_pass(view):
    """QTest-to-held readback + actual frameSwapped intervals, no image grabs."""
    swaps = []
    intervals = []
    input_ms = []
    trials = []
    callback = lambda: swaps.append(time.monotonic_ns())
    view.frameSwapped.connect(callback, Qt.ConnectionType.DirectConnection)
    try:
        for _ in range(6):
            for name, point in CONTACTS.items():
                view.rootObject().reset()
                QTest.mouseMove(view, QPoint(20, 20), 0)
                QTest.qWait(450)
                swaps.clear()
                start = time.monotonic_ns()
                press(view, point)
                input_ms.append((time.monotonic_ns() - start) / 1e6)
                QTest.qWait(280)
                press_swaps = list(swaps)
                swaps.clear()
                release(view, point)
                QTest.qWait(480)
                release_swaps = list(swaps)
                # Do not bridge the stationary hold between press and release,
                # or the idle gap between contacts, with a single interval.
                for phase, sample in (("press", press_swaps), ("release", release_swaps)):
                    sample_intervals = [(b - a) / 1e6 for a, b in zip(sample, sample[1:]) if b > a]
                    intervals.extend(sample_intervals)
                    trials.append({"contact": name, "phase": phase,
                                   "frame_swaps": len(sample), "intervals_ms": sample_intervals})
    finally:
        view.frameSwapped.disconnect(callback)
    return {
        "qt": qVersion(),
        "platform": os.environ.get("QT_QPA_PLATFORM"),
        "backend_requested": os.environ.get("QT_QUICK_BACKEND"),
        "input_dispatch_and_held_readback": distribution(input_ms),
        "frame_swapped_intervals": distribution(intervals),
        "frame_samples_complete": all(t["frame_swaps"] >= 2 for t in trials),
        "trials": trials,
        "limitations": "Offscreen QML fixture, QTest dispatch plus state readback; frameSwapped intervals are not GPU render time or input-to-photon. Hold gaps between phases and capture passes are excluded."
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    repo = args.repo.resolve()
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    # Import the fixture helper from the selected worktree, not the runner's own
    # checkout. This keeps palette paths, QML source and stand-ins paired.
    sys.path.insert(0, str(repo / "tests"))
    from qml_fixtures import prepare_imports

    app = QGuiApplication(sys.argv[:1])
    for mode in ("light", "dark"):
        dest = output / mode
        dest.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="mm-sugar-level-") as directory:
            work = Path(directory)
            imports = prepare_imports(work / "imports")
            source = work / "ContactStudy.qml"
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
            print(f"{mode}: {report['frame_swapped_intervals']['samples']} frame intervals, "
                  f"{report['input_dispatch_and_held_readback']['samples']} input samples",
                  flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
