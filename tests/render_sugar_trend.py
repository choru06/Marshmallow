#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Record actual production SystemWidget before/after. No synthetic chart pixels."""
import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from time import monotonic_ns

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")

from PySide6.QtCore import QPoint, QUrl, Qt, qVersion
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest

SCENE = '''
import QtQuick
import "%s" as Shell
Rectangle {
    id: root
    width: 680; height: 360
    color: theme.paper
    property bool night: false
    property int sampleStep: 0
    property int clicks: 0
    property real widgetWidth: 252
    readonly property var readings: [
        {cpuPercent: 9, memPercent: 40},
        {cpuPercent: 100, memPercent: 40},
        {cpuPercent: 35, memPercent: 41},
        {cpuPercent: 70, memPercent: 42},
        {cpuPercent: 4, memPercent: 43}
    ]
    readonly property int sampleCount: widget ? widget.cpuSamples.length : 0
    onSampleStepChanged: {
        if (!widget) return;
        if (sampleStep === 0) {
            widget.resetHistory();
        } else {
            widget.recordSample(readings[(sampleStep - 1) % readings.length], sampleStep * 3000);
        }
    }
    Shell.Config {
        id: theme
        Component.onCompleted: applyOptions(normalized({
            appearanceMode: root.night ? "dark" : "light",
            material: "milk", graphicsQuality: "balanced",
            animationsEnabled: true, reducedMotion: false
        }))
    }
    Text {
        x: 28; y: 24; text: "SUGAR TREND / OBSERVATION STUDY"
        color: theme.berry; font.pixelSize: 15
    }
    Text {
        x: 28; y: 52; text: "숫자와 그래프가 자리 잡는 기기 상태"
        color: theme.ink; font.pixelSize: 26; font.family: theme.fontFamily
    }
    Shell.SystemWidget {
        id: widget
        x: 28; y: 120
        width: root.widgetWidth; height: implicitHeight
        theme: theme
        battery: null
        metrics: root.readings[Math.max(0, root.sampleStep - 1) % root.readings.length]
        onControlsRequested: root.clicks += 1
    }
    Text {
        x: 28; y: 304
        text: "실제 QML 컴포넌트 / 동일 표본 / 동일 viewport"
        color: theme.secondary; font.pixelSize: 16; font.family: theme.fontFamily
    }
}
'''


def item(root, name):
    pending = [root]
    while pending:
        node = pending.pop()
        if node.objectName() == name:
            return node
        pending.extend(node.childItems())
    raise RuntimeError("Missing production item: " + name)


def summary(samples):
    sorted_values = sorted(samples)
    def p(f):
        return sorted_values[max(0, math.ceil(f * len(sorted_values)) - 1)] if sorted_values else None
    return {"count": len(samples), "p50Ms": p(.5), "p95Ms": p(.95), "rawMs": samples}


def pose(root):
    result = {}
    for name in ("cpu", "memory"):
        metric = item(root, "systemMetric_" + name)
        spark = item(root, "systemSparkline_" + name)
        result[name] = {"x": metric.x(), "y": metric.y(), "width": metric.width(),
                        "height": metric.height(), "graphVisible": spark.isVisible(),
                        "graphWidth": spark.width()}
    return result


def capture(view, path):
    image = view.grabWindow()
    if image.isNull() or not image.save(str(path)):
        raise RuntimeError("Capture failed: " + str(path))


def timing(view, root):
    swaps, updates, input_ms, gaps, trials = [], [], [], [], []
    def swapped():
        swaps.append(monotonic_ns())
    view.frameSwapped.connect(swapped, Qt.ConnectionType.DirectConnection)
    try:
        for trial in range(3):
            root.setProperty("sampleStep", 0)
            QTest.qWait(180)
            for step in range(1, 6):
                swaps.clear()
                start = monotonic_ns()
                root.setProperty("sampleStep", step)
                observed = root.property("sampleCount")
                updates.append((monotonic_ns() - start) / 1e6)
                if observed != step:
                    raise RuntimeError("Actual sample did not reach production graph")
                QTest.qWait(110)
                intervals = [(b-a)/1e6 for a,b in zip(swaps, swaps[1:])]
                gaps.extend(intervals)
                trials.append({"trial": trial, "sample": step, "frameSwaps": len(swaps),
                               "intervalsMs": intervals})
            button = item(root, "widgetSystemControls")
            p = button.mapToScene(button.boundingRect().center())
            before = root.property("clicks")
            start = monotonic_ns()
            QTest.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                             QPoint(round(p.x()), round(p.y())))
            input_ms.append((monotonic_ns() - start) / 1e6)
            if root.property("clicks") != before + 1:
                raise RuntimeError("Expected exactly one actual widget activation")
            QTest.qWait(350)
    finally:
        view.frameSwapped.disconnect(swapped)
    return {"sampleDispatchAndReadback": summary(updates), "clickDispatchAndReadback": summary(input_ms),
            "frameSwappedGaps": summary(gaps), "frameCadenceComplete": all(t["frameSwaps"] >= 2 for t in trials),
            "trials": trials, "limitations": "Offscreen state readback and frameSwapped cadence only, not GPU render time or input-to-photon. No image encoding in timing pass."}


def visual(view, root, out, work):
    frames = work / "frames"
    frames.mkdir()
    captures = []
    start = monotonic_ns()
    def hold(label, count=5):
        for _ in range(count):
            captures.append({"label": label, "elapsedMs": (monotonic_ns() - start)/1e6,
                             "layout": pose(root)})
            capture(view, frames / f"{len(captures)-1:05d}.png")
            QTest.qWait(40)
        capture(view, out / (label + ".png"))
    root.setProperty("sampleStep", 0)
    QTest.qWait(120)
    hold("01-no-history")
    for step in range(1, 6):
        root.setProperty("sampleStep", step)
        QTest.qWait(30)
        hold(f"{step+1:02d}-sample-{step}")
    root.setProperty("widgetWidth", 100)
    QTest.qWait(100)
    hold("07-narrow")
    root.setProperty("widgetWidth", 252)
    root.setProperty("sampleStep", 0)
    QTest.qWait(100)
    hold("08-reset")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-framerate", "25", "-i", str(frames / "%05d.png"), "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", str(out / "sugar-trend.mp4")], check=True)
    return {"nominalFps": 25, "captures": captures,
            "limitations": "Actual QML fixture grabs. PNG overhead is included in elapsed capture time only."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    repo = args.repo.resolve()
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(repo / "tests"))
    from qml_fixtures import prepare_imports
    app = QGuiApplication(sys.argv[:1])
    for mode in ("light", "dark"):
        dest = output / mode
        dest.mkdir()
        with tempfile.TemporaryDirectory(prefix="mm-sugar-trend-") as folder:
            work = Path(folder)
            imports = prepare_imports(work / "imports")
            source = work / "Trend.qml"
            source.write_text(SCENE.replace("%s", (repo / "companion-shell").as_uri(), 1), encoding="utf-8")
            view = QQuickView()
            view.engine().addImportPath(str(imports))
            warnings = []
            view.engine().warnings.connect(lambda values: warnings.extend(v.toString() for v in values))
            view.setInitialProperties({"night": mode == "dark"})
            view.setSource(QUrl.fromLocalFile(str(source)))
            if view.status() != QQuickView.Status.Ready:
                raise RuntimeError("\n".join(e.toString() for e in view.errors()))
            view.show()
            QTest.qWait(600)
            root = view.rootObject()
            report = timing(view, root)
            report.update(visual(view, root, dest, work))
            report.update({"appearance": mode, "qt": qVersion(),
                           "sourceCommit": subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip(),
                           "backend": os.environ.get("QT_QUICK_BACKEND"), "warnings": warnings})
            (dest / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            view.close()
            view.deleteLater()
            app.processEvents()
            if warnings:
                raise RuntimeError(warnings)
    return 0


if __name__ == "__main__":
    sys.exit(main())
