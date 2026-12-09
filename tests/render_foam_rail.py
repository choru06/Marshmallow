#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Paired production AdjustRow evidence; offscreen, not display latency."""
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

from PySide6.QtCore import QPoint, QPointF, QUrl, Qt, qVersion
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView, QQuickItem
from PySide6.QtTest import QTest

SCENE = '''
import QtQuick
import "%s" as Shell
Rectangle {
    id: root
    width: 720; height: 320
    property bool night: false
    property real setting: 50
    property int writes: 0
    color: theme.paper
    Shell.Config {
        id: theme
        Component.onCompleted: applyOptions(normalized({
            appearanceMode: root.night ? "dark" : "light",
            material: "milk", animationsEnabled: true, reducedMotion: false,
            motionStrength: 1, motionDistance: 12, graphicsQuality: "balanced",
            glossStrength: 60, textureStrength: 45
        }))
    }
    Text {
        x: 32; y: 28
        text: "FOAM RAIL / CONTACT STUDY"
        color: theme.berry; font.pixelSize: 15
    }
    Text {
        x: 32; y: 58
        text: "손끝에서 부풀고 가라앉는 조절 표면"
        color: theme.ink; font.pixelSize: 26
        font.family: theme.fontFamily
    }
    Rectangle {
        x: 32; y: 112; width: parent.width - 64; height: 116
        radius: 24; color: theme.card
        Shell.AdjustRow {
            id: row
            anchors.centerIn: parent
            width: parent.width - 32; height: implicitHeight
            theme: theme; keyName: "foam"; title: "탄성"
            minimum: 0; maximum: 100; increment: 5
            unit: "%"; divider: false; value: root.setting
            onSettled: amount => { root.setting = amount; root.writes += 1 }
        }
    }
    Text {
        x: 32; y: 255
        text: "같은 입력 좌표 · 실제 설정과 동일한 길이"
        color: theme.secondary; font.pixelSize: 16
        font.family: theme.fontFamily
    }
}
'''


def item(root, name):
    stack = [root]
    while stack:
        node = stack.pop()
        if node.objectName() == name:
            return node
        stack.extend(node.childItems())
    raise RuntimeError("Missing item: " + name)


def point(slider, fraction):
    # Qt Slider has a fixed 28px handle plane; sample legal centers.
    handle = slider.property("handle")
    w = handle.width()
    p = slider.mapToScene(QPointF(w / 2 + (slider.width() - w) * fraction,
                                  slider.height() / 2))
    return QPoint(round(p.x()), round(p.y()))


def summary(values):
    ordered = sorted(values)
    def p(f):
        return ordered[max(0, math.ceil(len(ordered) * f) - 1)] if ordered else None
    return {"count": len(values), "p50Ms": p(.5), "p95Ms": p(.95), "rawMs": values}


def reset(view, root):
    root.setProperty("setting", 50)
    QTest.mouseMove(view, QPoint(12, 12))
    QTest.qWait(350)


def press(view, slider, destination):
    QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, destination)
    if not slider.property("pressed"):
        raise RuntimeError("Input did not reach actual AdjustRow slider")


def release(view, root, slider, destination):
    before = root.property("writes")
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, destination)
    # Actual AdjustRow defers its commit to Qt.callLater.
    for _ in range(20):
        if root.property("writes") != before:
            break
        QTest.qWait(10)
    if slider.property("pressed") or root.property("writes") != before + 1:
        raise RuntimeError("Expected one actual slider commit")
    if abs(root.property("setting") - slider.property("value")) > 0.001:
        raise RuntimeError("Preview and committed value differ")


def timing(view, root, slider):
    swaps, inputs, gaps, trials = [], [], [], []
    def swapped():
        swaps.append(monotonic_ns())
    view.frameSwapped.connect(swapped, Qt.ConnectionType.DirectConnection)
    try:
        for i in range(12):
            reset(view, root)
            destination = point(slider, .85 if i % 2 == 0 else .15)
            swaps.clear()
            start = monotonic_ns()
            press(view, slider, destination)
            inputs.append((monotonic_ns() - start) / 1e6)
            QTest.qWait(250)
            down = list(swaps)
            swaps.clear()
            release(view, root, slider, destination)
            QTest.qWait(450)
            up = list(swaps)
            for phase, stamps in (("press", down), ("release", up)):
                intervals = [(b-a)/1e6 for a,b in zip(stamps, stamps[1:])]
                gaps.extend(intervals)
                trials.append({"phase": phase, "frameSwaps": len(stamps), "intervalsMs": intervals})
    finally:
        view.frameSwapped.disconnect(swapped)
    return {"inputDispatchAndReadback": summary(inputs), "frameSwappedGaps": summary(gaps),
            "frameCadenceComplete": all(t["frameSwaps"] >= 2 for t in trials), "trials": trials,
            "limitations": "QTest dispatch/state readback and offscreen frameSwapped cadence only; not GPU render time or physical input-to-photon latency. No image grabs in timing pass."}


def grab(view, path):
    image = view.grabWindow()
    if image.isNull() or not image.save(str(path)):
        raise RuntimeError("Capture failed: " + str(path))


def visual(view, root, slider, rail, dest, work):
    frames = work / "frames"
    frames.mkdir()
    times, poses = [], []
    start = monotonic_ns()
    def frame():
        times.append((monotonic_ns() - start) / 1e6)
        poses.append({"height": rail.height(), "width": rail.width(),
                      "x": rail.x(), "value": slider.property("value"),
                      "reported": root.property("setting")})
        grab(view, frames / f"{len(times)-1:05d}.png")
    def hold(n):
        for _ in range(n):
            frame()
            QTest.qWait(40)
    reset(view, root)
    grab(view, dest / "01-rest.png")
    hold(4)
    target = point(slider, .85)
    press(view, slider, target)
    hold(8)
    grab(view, dest / "02-pressed.png")
    if root.property("setting") != 50:
        raise RuntimeError("A held preview changed the actual setting")
    release(view, root, slider, target)
    hold(12)
    grab(view, dest / "03-settled.png")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-framerate", "25",
                    "-i", str(frames / "%05d.png"), "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    str(dest / "foam-rail.mp4")], check=True)
    return {"nominalFps": 25, "elapsedCaptureMs": times, "paintedRailPoses": poses,
            "limitations": "Actual QML fixture captures, PNG overhead included only in capture times."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    repo = args.repo.resolve()
    out = args.output_dir.resolve()
    out.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(repo / "tests"))
    from qml_fixtures import prepare_imports
    app = QGuiApplication(sys.argv[:1])
    for mode in ("light", "dark"):
        dest = out / mode
        dest.mkdir()
        with tempfile.TemporaryDirectory(prefix="mm-foam-rail-") as folder:
            work = Path(folder)
            imports = prepare_imports(work / "imports")
            source = work / "FoamRail.qml"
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
            QTest.qWait(700)
            root = view.rootObject()
            slider = item(root, "foamSlider")
            rail = item(root, "foamRail")
            if not isinstance(slider, QQuickItem):
                raise RuntimeError("Slider is not a QQuickItem")
            report = timing(view, root, slider)
            report.update(visual(view, root, slider, rail, dest, work))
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
