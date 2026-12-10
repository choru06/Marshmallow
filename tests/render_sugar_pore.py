#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Actual MaterialSurface resize evidence; timing excludes window grabs."""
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

from PySide6.QtGui import QGuiApplication
from PySide6.QtCore import QPoint, QUrl, Qt, qVersion
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from render_sugar_skin import capture, distribution
from sugar_evidence import EvidenceWarnings, render_scene

SCENE = '''
import QtQuick
import "__SHELL_URI__" as Shell
Rectangle {
    id: root
    width: 720; height: 360
    property bool night: false
    property string quality: "balanced"
    property int clicks: 0
    readonly property bool resizing: resize.running
    readonly property real sampleWidth: sample.width
    readonly property bool ready: !!sample.finishRaster && sample.finishRaster.available
        && sample.finishRaster.visible && sample.finishRaster.width === sample.width
    color: fixtureTheme.paper
    Shell.Config {
        id: fixtureTheme
        Component.onCompleted: applyOptions(normalized({
            appearanceMode: root.night ? "dark" : "light",
            material: "marshmallow", animationsEnabled: true, reducedMotion: false,
            graphicsQuality: root.quality, glossStrength: 60, textureStrength: 100
        }))
    }
    Text {
        x: 32; y: 22; text: "SUGAR PORE / " + root.quality.toUpperCase()
        color: fixtureTheme.berry; font.pixelSize: 15
    }
    Text {
        x: 32; y: 50; text: "늘어나는 설탕막"
        color: fixtureTheme.ink; font.pixelSize: 26; font.family: fixtureTheme.fontFamily
    }
    Shell.MaterialSurface {
        id: sample
        x: 64; y: 102; width: 136; height: 144
        radius: 24
        theme: fixtureTheme
        materialOverride: "marshmallow"
        decorationOverride: "none"
        effectLayersOverride: []
        Text {
            anchors.centerIn: parent
            text: "설탕막"; color: fixtureTheme.ink
            font.family: fixtureTheme.fontFamily; font.pixelSize: 22
        }
    }
    NumberAnimation {
        id: resize
        target: sample; property: "width"
        duration: 400; easing.type: Easing.InOutCubic
    }
    Shell.TouchButton {
        x: 260; y: 290; width: 200; height: 48
        theme: fixtureTheme
        text: "크기 바꾸기"
        onClicked: {
            root.clicks++;
            resize.to = sample.width < 300 ? 424 : 136;
            resize.restart();
        }
    }
}
'''

def wait_ready(view, width):
    root = view.rootObject()
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        if (not root.property("resizing") and root.property("ready")
                and abs(root.property("sampleWidth") - width) < .001):
            QTest.qWait(40)
            return
        QTest.qWait(10)
    raise RuntimeError(f"Marshmallow raster did not settle at width {width}")

def click(view):
    root = view.rootObject()
    before = root.property("clicks")
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(360, 314), 0)
    if root.property("clicks") != before + 1 or not root.property("resizing"):
        raise RuntimeError("production resize button did not dispatch exactly once")

def timing(view):
    swaps, inputs, trials = [], [], []
    callback = lambda: swaps.append(time.monotonic_ns())
    view.frameSwapped.connect(callback, Qt.ConnectionType.DirectConnection)
    try:
        for i in range(6):
            swaps.clear()
            start = time.monotonic_ns()
            click(view)
            inputs.append((time.monotonic_ns() - start) / 1e6)
            wait_ready(view, 424 if i % 2 == 0 else 136)
            delta = [(b-a)/1e6 for a,b in zip(swaps,swaps[1:]) if b>a]
            trials.append({"frame_swaps":len(swaps), "intervals_ms":delta})
    finally:
        view.frameSwapped.disconnect(callback)
    return {
        "input_dispatch_and_resize_readback": distribution(inputs),
        "frame_swapped_intervals": distribution([v for t in trials for v in t["intervals_ms"]]),
        "frame_samples_complete": all(t["frame_swaps"] >= 2 for t in trials),
        "trials": trials,
        "limitations": "Offscreen software fixture, not physical input-to-photon or GPU render time."
    }

def visual(view, dest, work):
    frames = work / "pore-frames"
    frames.mkdir()
    stamps = []
    start = time.monotonic_ns()
    root = view.rootObject()
    def frame(phase):
        capture(view, frames / f"{len(stamps):05d}.png")
        stamps.append({"phase":phase, "elapsed_ms":(time.monotonic_ns()-start)/1e6,
                       "width":root.property("sampleWidth")})
    wait_ready(view, 136)
    capture(view, dest / "compact.png")
    frame("compact")
    click(view)
    for _ in range(16):
        QTest.qWait(33)
        frame("expand")
    wait_ready(view, 424)
    capture(view, dest / "expanded.png")
    frame("expanded")
    click(view)
    for _ in range(16):
        QTest.qWait(33)
        frame("contract")
    wait_ready(view, 136)
    capture(view, dest / "settled.png")
    frame("settled")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-framerate", "30", "-i", str(frames / "%05d.png"),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(dest / "resize.mp4")], check=True)
    (dest / "capture-times.json").write_text(json.dumps({
        "frames":stamps, "video_fps":30,
        "note":"Fixed playback of real QML grabs; grab cost is not frame time."
    }, indent=2)+"\n", encoding="utf-8")

def render_study(app, repo, output):
    from qml_fixtures import prepare_imports
    for appearance in ("light", "dark"):
        for quality in ("balanced", "detail"):
            dest = output / appearance / quality
            dest.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="mm-sugar-pore-") as directory:
                work = Path(directory)
                imports = prepare_imports(work / "imports")
                source = work / "PoreStudy.qml"
                source.write_text(render_scene(SCENE, repo / "companion-shell"), encoding="utf-8")
                view = QQuickView()
                warnings = EvidenceWarnings()
                view.engine().warnings.connect(warnings.collect)
                view.engine().addImportPath(str(imports))
                view.setInitialProperties({"night":appearance == "dark", "quality":quality})
                try:
                    view.setSource(QUrl.fromLocalFile(str(source)))
                    if view.status() != QQuickView.Status.Ready:
                        raise RuntimeError("\n".join(e.toString() for e in view.errors()))
                    view.show()
                    wait_ready(view, 136)
                    warnings.verify(dest, "ready")
                    report = timing(view)
                    report.update(appearance=appearance, quality=quality, qt=qVersion(),
                                  source_commit=subprocess.check_output(
                                      ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip())
                    (dest / "timing.json").write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
                    visual(view, dest, work)
                finally:
                    try:
                        warnings.verify(dest, "captured")
                    finally:
                        view.close()
                        view.deleteLater()
                        app.processEvents()



BUDGET_SCENE = '''
import QtQuick
import "__SHELL_URI__" as Shell
Rectangle {
    id: root
    width: 440; height: 260
    color: config.paper
    property bool night: false
    property int glossProbe: 0
    property int effectProbe: 0
    property int ornamentProbe: 0
    property int paints: 0
    readonly property bool hasBudgetPolicy: probe["firstFinishRequested"] !== undefined
    readonly property bool allocated: !!probe.finishRaster
    readonly property bool ready: allocated && probe.finishRaster.available
    Shell.Config {
        id: config
        Component.onCompleted: applyOptions(normalized({
            appearanceMode: root.night ? "dark" : "light",
            material: "marshmallow", animationsEnabled: false, reducedMotion: true
        }))
    }
    Shell.MaterialSurface {
        id: probe
        anchors.centerIn: parent
        width: 330; height: 176
        theme: config
        materialOverride: "marshmallow"
        decorationOverride: "none"
        effectLayersOverride: []
        glossOverride: root.glossProbe
        textureOverride: 0
        effectStrengthOverride: root.effectProbe
        decorationStrengthOverride: root.ornamentProbe
    }
    Connections {
        target: probe.finishRaster
        function onPaint(region) { root.paints++; }
    }
}
'''


def render_budget(app, repo, output):
    """Measure actual allocation/paint work and check clear/restore pixels."""
    from qml_fixtures import prepare_imports
    for night in (False, True):
        dest = output / "zero-contribution" / ("dark" if night else "light")
        dest.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="mm-finish-budget-") as folder:
            work = Path(folder)
            source = work / "Budget.qml"
            source.write_text(render_scene(BUDGET_SCENE, repo / "companion-shell"), encoding="utf-8")
            view = QQuickView()
            warnings = EvidenceWarnings()
            view.engine().warnings.connect(warnings.collect)
            view.engine().addImportPath(str(prepare_imports(work / "imports")))
            view.setInitialProperties({"night": night})
            try:
                view.setSource(QUrl.fromLocalFile(str(source)))
                if view.status() != QQuickView.Status.Ready:
                    raise RuntimeError("\\n".join(e.toString() for e in view.errors()))
                view.show()
                QTest.qWait(200)
                root = view.rootObject()
                new_contract = root.property("hasBudgetPolicy")
                initially_allocated = root.property("allocated")
                if new_contract and initially_allocated:
                    raise RuntimeError("Dormant surface allocated a raster before first visible contribution")
                initial = view.grabWindow()
                if initial.isNull() or not initial.save(str(dest / "initial.png")):
                    raise RuntimeError("Initial budget image unavailable")
                started = time.monotonic_ns()
                root.setProperty("glossProbe", 80)
                deadline = time.monotonic() + 3
                while not root.property("ready") and time.monotonic() < deadline:
                    QTest.qWait(10)
                if not root.property("ready"):
                    raise RuntimeError("Enabled optical surface failed to allocate")
                ready_ms = (time.monotonic_ns() - started) / 1e6
                QTest.qWait(150)
                painted = view.grabWindow()
                if painted == initial or not painted.save(str(dest / "enabled.png")):
                    raise RuntimeError("Visible gloss did not change pixels")
                before_clear = root.property("paints")
                root.setProperty("glossProbe", 0)
                QTest.qWait(150)
                clear_paints = root.property("paints") - before_clear
                cleared = view.grabWindow()
                if cleared != initial or not cleared.save(str(dest / "cleared.png")):
                    raise RuntimeError("Empty optical surface did not restore initial pixels")
                if clear_paints < 1 or not root.property("allocated"):
                    raise RuntimeError("Used raster did not clear and retain its allocation")
                before_idle = root.property("paints")
                dispatch = []
                for i in range(12):
                    started = time.monotonic_ns()
                    root.setProperty("effectProbe", i * 8)
                    root.setProperty("ornamentProbe", 100 - i * 8)
                    dispatch.append((time.monotonic_ns() - started) / 1e6)
                    QTest.qWait(40)
                QTest.qWait(100)
                idle_paints = root.property("paints") - before_idle
                if new_contract and idle_paints != 0:
                    raise RuntimeError("Dormant channels requested unnecessary paint")
                if view.grabWindow() != initial:
                    raise RuntimeError("Dormant edits changed the cleared pixels")
                report = {"new_contract": new_contract, "initial_raster_allocated": initially_allocated,
                          "ready_elapsed_ms": ready_ms, "clear_paints": clear_paints,
                          "dormant_paints": idle_paints, "dormant_edit_dispatch": distribution(dispatch),
                          "pixel_restore_equal": True, "qt": qVersion(),
                          "source_commit": subprocess.check_output(
                              ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip(),
                          "limitations": "Offscreen software, allocation readback and paint signals; not GPU latency."}
                (dest / "budget.json").write_text(json.dumps(report, indent=2) + "\\n", encoding="utf-8")
                print(f"Zero contribution {dest.name}: {report}", flush=True)
            finally:
                try:
                    warnings.verify(dest, "budget")
                finally:
                    view.close()
                    view.deleteLater()
                    app.processEvents()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    repo, output = args.repo.resolve(), args.output_dir.resolve()
    sys.path.insert(0, str(repo / "tests"))
    app = QGuiApplication(sys.argv[:1])
    render_study(app, repo, output)
    render_budget(app, repo, output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
