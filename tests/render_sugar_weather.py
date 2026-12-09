#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Paired production WeatherWidget captures, using deterministic observed fixtures."""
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
from PySide6.QtCore import QPointF, QUrl, Qt, qVersion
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
    width: 600; height: 360
    property bool night: false
    readonly property int index: fixtureWeather.index
    color: fixtureTheme.paper
    function resetObservation() { fixtureWeather.index = 0; }
    function setAppearance(quality, contrast, opacityReduced) {
        fixtureTheme.graphicsQuality = quality;
        fixtureTheme.highContrast = contrast;
        fixtureTheme.reduceTransparency = opacityReduced;
    }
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
        id: fixtureWeather
        property int index: 0
        readonly property var codes: [0, 0, 3, 61, 73, 95, 45]
        property bool enabled: true
        property bool locationValid: true
        property bool dataValid: true
        property bool stale: false
        property bool loading: false
        property string error: ""
        property string units: "celsius"
        property string locationName: "마시멜로 관측 견본"
        property double clockNow: 1796760000000
        readonly property var data: ({code: codes[index], isDay: index !== 1,
            temperature: [18, 8, 12, 6, -3, 15, 5][index],
            apparent: [17, 7, 11, 5, -4, 14, 4][index],
            wind: 12, precipitation: index === 3 || index === 5 ? 1.2 : 0,
            snowfall: index === 4 ? 0.5 : 0, fetchedAt: clockNow - 60000, updatedAt: clockNow - 900000})
        function refresh() { index = (index + 1) % codes.length; return true; }
        function refreshIfDue() {}
    }
    Text {
        x: 30; y: 22
        text: "OBSERVED WEATHER / STUDY"
        color: fixtureTheme.berry; font.pixelSize: 15
    }
    Rectangle {
        x: 90; y: 70; width: 420; height: 250
        radius: 28; color: fixtureTheme.card
        Shell.WeatherWidget {
            x: 24; y: 22; width: 372
            theme: fixtureTheme; weather: fixtureWeather; compact: true
        }
    }
}
'''
LABELS = ("sun", "moon", "cloud", "rain", "snow", "storm", "fog")


def click_refresh(view):
    root = view.rootObject()
    button = root.findChild(QQuickItem, "weatherRefresh")
    if button is None or not button.isVisible() or not button.isEnabled():
        raise RuntimeError("production refresh button unavailable")
    point = button.mapToScene(QPointF(button.width()/2, button.height()/2)).toPoint()
    before = root.property("index")
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point, 0)
    if root.property("index") != (before + 1) % len(LABELS):
        raise RuntimeError("refresh did not cycle one observed fixture")


def timing_pass(view):
    swaps, intervals, inputs, trials = [], [], [], []
    def callback():
        swaps.append(time.monotonic_ns())
    view.frameSwapped.connect(callback, Qt.ConnectionType.DirectConnection)
    try:
        for _ in range(21):
            QTest.qWait(450)
            swaps.clear()
            start = time.monotonic_ns()
            click_refresh(view)
            inputs.append((time.monotonic_ns() - start) / 1e6)
            QTest.qWait(480)
            delta = [(b-a)/1e6 for a,b in zip(swaps,swaps[1:]) if b>a]
            intervals.extend(delta)
            trials.append({"observation": LABELS[view.rootObject().property("index")],
                           "frame_swaps": len(swaps), "intervals_ms": delta})
    finally:
        view.frameSwapped.disconnect(callback)
    return {"qt": qVersion(), "platform": os.environ.get("QT_QPA_PLATFORM"),
            "backend_requested": os.environ.get("QT_QUICK_BACKEND"),
            "input_dispatch_and_mock_observation_readback": distribution(inputs),
            "frame_swapped_intervals": distribution(intervals),
            "frame_samples_complete": all(t["frame_swaps"] >= 2 for t in trials),
            "trials": trials,
            "limitations": "Offscreen production widget with simulated observations. No network, GPU render time, or input-to-photon claim."}


def visual_pass(view, output, work):
    root = view.rootObject()
    root.resetObservation()
    QTest.qWait(500)
    frames = work / "frames"
    frames.mkdir()
    index = 0
    stamps = []
    start = time.monotonic_ns()
    for label_index, label in enumerate(LABELS):
        if label_index:
            click_refresh(view)
        for _ in range(12):
            QTest.qWait(40)
            capture(view, frames / f"{index:05d}.png")
            stamps.append(round((time.monotonic_ns() - start) / 1e6, 3))
            index += 1
        capture(view, output / f"{label}.png")
    root.setAppearance("simple", False, False)
    QTest.qWait(100)
    capture(view, output / "simple.png")
    root.setAppearance("balanced", True, False)
    QTest.qWait(100)
    capture(view, output / "high-contrast.png")
    root.setAppearance("balanced", False, True)
    QTest.qWait(100)
    capture(view, output / "reduce-transparency.png")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-framerate", "25", "-i", str(frames / "%05d.png"),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    str(output / "observations.mp4")], check=True)
    (output / "capture-times.json").write_text(json.dumps({
        "capture_elapsed_ms": stamps, "video_fps": 25,
        "note": "Real QML grabWindow images; capture pass is separate from timing."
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
        with tempfile.TemporaryDirectory(prefix="mm-weather-") as directory:
            work = Path(directory)
            imports = prepare_imports(work / "imports")
            source = work / "WeatherStudy.qml"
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
