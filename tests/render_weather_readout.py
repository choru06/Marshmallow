#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Render production WeatherWidget at matching sizes and scale, not live weather."""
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

from PySide6.QtCore import QPointF, QUrl, Qt, qVersion
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickItem, QQuickView
from PySide6.QtTest import QTest

SCENE = '''
import QtQuick
import "%s" as Shell
Rectangle {
    id: root
    width: 640; height: 760
    color: theme.paper
    property bool night: false
    property real cardWidth: 420
    property real readingScale: 1
    onReadingScaleChanged: if (theme) theme.textScale = readingScale
    property bool showError: false
    property int refreshCount: 0
    Shell.Config {
        id: theme
        Component.onCompleted: applyOptions(normalized({
            appearanceMode: root.night ? "dark" : "light",
            material: "milk", animationsEnabled: true, reducedMotion: false,
            motionDistance: 12, graphicsQuality: "balanced",
            glossStrength: 60, textureStrength: 45,
            textScale: root.readingScale
        }))
    }
    QtObject {
        id: observed
        property bool enabled: true
        property bool locationValid: true
        property bool dataValid: true
        property bool stale: root.showError
        property bool loading: false
        property string error: root.showError ? "관측 갱신 실패" : ""
        property string units: "celsius"
        property string locationName: "마시멜로 관측 견본"
        property double clockNow: 1796760000000
        readonly property var data: ({
            code: root.refreshCount % 2 === 0 ? 71 : 95,
            isDay: true,
            temperature: root.refreshCount % 2 === 0 ? -35 : -28,
            apparent: -40, wind: 12, precipitation: 1.2, snowfall: 0.5,
            fetchedAt: clockNow - 60000, updatedAt: clockNow - 900000
        })
        function refresh() { root.refreshCount += 1; return true; }
        function refreshIfDue() {}
    }
    Text {
        x: 28; y: 24; text: "SUGAR WEATHER / READING STUDY"
        color: theme.berry; font.pixelSize: 15
    }
    Text {
        x: 28; y: 52; text: "온도는 잘리지 않아야 합니다"
        color: theme.ink; font.family: theme.fontFamily; font.pixelSize: 26
    }
    Rectangle {
        x: 28; y: 104
        width: root.cardWidth + 24
        height: widget.implicitHeight + 24
        radius: 24; color: theme.card
        Shell.WeatherWidget {
            id: widget
            x: 12; y: 12; width: root.cardWidth
            theme: theme; weather: observed; compact: true
        }
    }
}
'''
CASES = (("wide", 420, 1.0, False), ("narrow", 180, 1.3, False),
         ("tiny", 100, 1.3, True))


def find(view, name):
    item = view.rootObject().findChild(QQuickItem, name)
    if item is None:
        raise RuntimeError("Missing actual widget item: " + name)
    return item


def grab(view, path):
    img = view.grabWindow()
    if img.isNull() or not img.save(str(path)):
        raise RuntimeError("Image capture failed: " + str(path))


def configure(view, case):
    _, width, scale, error = case
    root = view.rootObject()
    root.setProperty("cardWidth", width)
    root.setProperty("readingScale", scale)
    root.setProperty("showError", error)
    root.setProperty("refreshCount", 0)
    QTest.qWait(400)


def click(view):
    root = view.rootObject()
    refresh = find(view, "weatherRefresh")
    if not refresh.isVisible() or not refresh.isEnabled():
        raise RuntimeError("Actual refresh control unavailable")
    point = refresh.mapToScene(QPointF(refresh.width()/2, refresh.height()/2)).toPoint()
    before = root.property("refreshCount")
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
    if root.property("refreshCount") != before + 1:
        raise RuntimeError("Refresh did not update actual widget observation")


def pose(view):
    row = find(view, "weatherReadingRow")
    readout = find(view, "weatherTemperature")
    refresh = find(view, "weatherRefresh")
    glyph = find(view, "weatherObservationGlyph")
    def bounds(item):
        p = item.mapToScene(QPointF(0, 0))
        return [p.x(), p.y(), item.width(), item.height()]
    return {"columns": row.property("columns"), "row": bounds(row),
            "readout": bounds(readout), "text": readout.property("text"),
            "contentWidth": readout.property("contentWidth"),
            "truncated": readout.property("truncated"),
            "fontPx": readout.property("font").pixelSize(),
            "refresh": bounds(refresh), "glyph": bounds(glyph)}


def stats(values):
    sorted_values = sorted(values)
    def p(f):
        return sorted_values[max(0, math.ceil(f*len(sorted_values))-1)] if sorted_values else None
    return {"count": len(values), "p50Ms": p(.5), "p95Ms": p(.95), "rawMs": values}


def timings(view):
    swaps = []
    reports = {}
    def swapped():
        swaps.append(monotonic_ns())
    view.frameSwapped.connect(swapped, Qt.ConnectionType.DirectConnection)
    try:
        for case in CASES:
            configure(view, case)
            inputs, gaps, trials = [], [], []
            for _ in range(6):
                swaps.clear()
                start = monotonic_ns()
                click(view)
                inputs.append((monotonic_ns()-start)/1e6)
                QTest.qWait(500)
                intervals = [(b-a)/1e6 for a,b in zip(swaps, swaps[1:]) if b>a]
                gaps.extend(intervals)
                trials.append({"frameSwaps":len(swaps), "intervalsMs":intervals})
            reports[case[0]] = {"dispatchReadback":stats(inputs), "frameSwappedGaps":stats(gaps),
                "frameCadenceComplete":all(t["frameSwaps"]>=2 for t in trials), "trials":trials}
    finally:
        view.frameSwapped.disconnect(swapped)
    return reports


def visuals(view, out, work, require_reflow):
    frames = work / "frames"
    frames.mkdir()
    data = {}
    frame_number = 0
    for index, case in enumerate(CASES):
        configure(view, case)
        before = pose(view)
        if require_reflow:
            if before["columns"] != 3-index or before["truncated"] or before["contentWidth"] > before["readout"][2]+1:
                raise RuntimeError("Candidate readout clipped: " + repr(before))
            if min(before["refresh"][2:]) < 48:
                raise RuntimeError("Candidate refresh below touch target")
        grab(view, out / (case[0]+"-rest.png"))
        for _ in range(4):
            grab(view, frames / f"{frame_number:05d}.png")
            frame_number += 1
            QTest.qWait(40)
        click(view)
        for _ in range(12):
            grab(view, frames / f"{frame_number:05d}.png")
            frame_number += 1
            QTest.qWait(40)
        grab(view, out / (case[0]+"-updated.png"))
        after = pose(view)
        if require_reflow and (after["truncated"] or after["contentWidth"] > after["readout"][2]+1):
            raise RuntimeError("Candidate updated readout clipped: " + repr(after))
        data[case[0]] = {"width":case[1], "textScale":case[2], "mockError":case[3],
                        "beforeRefresh":before, "afterRefresh":after}
    subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-y",
                    "-framerate","25","-i",str(frames/"%05d.png"),
                    "-c:v","libx264","-pix_fmt","yuv420p",str(out/"readout.mp4")], check=True)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--require-reflow", action="store_true")
    args = parser.parse_args()
    repo = args.repo.resolve()
    output = args.output_dir.resolve()
    sys.path.insert(0, str(repo/"tests"))
    from qml_fixtures import prepare_imports
    app = QGuiApplication(sys.argv[:1])
    for mode in ("light","dark"):
        dest = output/mode
        dest.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="mm-weather-readout-") as directory:
            work = Path(directory)
            imports = prepare_imports(work/"imports")
            source = work/"WeatherReadout.qml"
            source.write_text(SCENE.replace("%s",(repo/"companion-shell").as_uri(),1),encoding="utf-8")
            view = QQuickView()
            view.engine().addImportPath(str(imports))
            warnings = []
            view.engine().warnings.connect(lambda items: warnings.extend(e.toString() for e in items))
            view.setInitialProperties({"night":mode=="dark"})
            view.setSource(QUrl.fromLocalFile(str(source)))
            if view.status()!=QQuickView.Status.Ready:
                raise RuntimeError("\n".join(e.toString() for e in view.errors()))
            view.show()
            QTest.qWait(600)
            report = {"appearance":mode,"qt":qVersion(),
                      "sourceCommit":subprocess.check_output(["git","-C",str(repo),"rev-parse","HEAD"],text=True).strip(),
                      "backend":os.environ.get("QT_QUICK_BACKEND"),
                      "timing":timings(view)}
            report["layout"] = visuals(view,dest,work,args.require_reflow)
            report["warnings"] = warnings
            report["limitations"] = "Actual QML offscreen widget with simulated observations. State readback and frameSwapped intervals, not physical input-to-photon or GPU render time. Capture separated from timing."
            (dest/"report.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
            view.close()
            view.deleteLater()
            app.processEvents()
            if warnings:
                raise RuntimeError(warnings)
    return 0


if __name__ == "__main__":
    sys.exit(main())
