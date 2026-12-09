#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Actual SquircleSurface pixels and controlled resize timing."""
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
from render_sugar_skin import capture, distribution
from sugar_evidence import EvidenceWarnings, render_scene

SCENE = '''
import QtQuick
import QtQuick.Controls.Basic
import "__SHELL_URI__" as Shell

Rectangle {
    id: root
    width: 720; height: 420
    property bool night: false
    property int clicks: 0
    readonly property bool moving: resize.running
    readonly property real sampleWidth: card.width
    readonly property color cream: night ? "#40343d" : "#fff6ee"
    readonly property color ink: night ? "#ffe9e4" : "#493239"
    color: night ? "#211d24" : "#f1ced4"
    Text {
        x: 32; y: 24
        text: "SUGAR CURVE / CONTINUOUS CONTOUR"
        font.pixelSize: 17; color: root.ink
    }
    Shell.SquircleSurface {
        id: card
        x: 40; y: 84; width: 168; height: 112
        radius: 14; color: root.cream
        stroke: root.ink; strokeWidth: 1
        Text {
            anchors.centerIn: parent
            text: "창 미리보기"; color: root.ink; font.pixelSize: 17
        }
    }
    Shell.SquircleSurface {
        x: 356; y: 84; width: 296; height: 240
        radius: 110; color: root.cream
        stroke: root.ink; strokeWidth: 2
        Text {
            anchors.centerIn: parent
            text: "확대 곡률 견본"; color: root.ink; font.pixelSize: 20
        }
    }
    NumberAnimation {
        id: resize
        target: card; property: "width"; duration: 360
        easing.type: Easing.InOutCubic
    }
    Button {
        x: 40; y: 350; width: 200; height: 48
        text: "크기 바꾸기"
        onClicked: {
            root.clicks++;
            resize.to = card.width < 200 ? 280 : 168;
            resize.restart();
        }
    }
}
'''

def click(view):
    root = view.rootObject()
    before = root.property("clicks")
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(140, 374), 0)
    if root.property("clicks") != before + 1 or not root.property("moving"):
        raise RuntimeError("fixture click did not dispatch")

def settle(view, width):
    root = view.rootObject()
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        if not root.property("moving") and abs(root.property("sampleWidth") - width) < .001:
            QTest.qWait(40)
            return
        QTest.qWait(10)
    raise RuntimeError("resize did not settle")

def timing(view):
    swaps, inputs, trials = [], [], []
    callback = lambda: swaps.append(time.monotonic_ns())
    view.frameSwapped.connect(callback, Qt.ConnectionType.DirectConnection)
    try:
        for i in range(6):
            swaps.clear()
            start = time.monotonic_ns()
            click(view)
            inputs.append((time.monotonic_ns()-start)/1e6)
            settle(view, 280 if i%2 == 0 else 168)
            intervals = [(b-a)/1e6 for a,b in zip(swaps,swaps[1:]) if b>a]
            trials.append({"frame_swaps":len(swaps),"intervals_ms":intervals})
    finally:
        view.frameSwapped.disconnect(callback)
    return {"dispatch_readback":distribution(inputs),
            "frame_swapped":distribution([v for t in trials for v in t["intervals_ms"]]),
            "frame_samples_complete":all(t["frame_swaps"]>=2 for t in trials),
            "trials":trials,
            "limitations":"Offscreen software, fixture input and resize, not GPU frame time or input-to-photon."}

def visuals(view,dest,work):
    frames=work/"frames"
    frames.mkdir()
    times=[]
    started=time.monotonic_ns()
    def frame():
        capture(view,frames/f"{len(times):05d}.png")
        times.append((time.monotonic_ns()-started)/1e6)
    capture(view,dest/"rest.png")
    frame()
    for width in (280,168):
        click(view)
        for _ in range(15):
            QTest.qWait(33)
            frame()
        settle(view,width)
        capture(view,dest/f"width-{width}.png")
        frame()
    subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-y","-framerate","30",
                    "-i",str(frames/"%05d.png"),"-c:v","libx264","-pix_fmt","yuv420p",
                    str(dest/"resize.mp4")],check=True)
    (dest/"capture-times.json").write_text(json.dumps({"elapsed_ms":times,"video_fps":30},indent=2)+"\n")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo",type=Path,required=True)
    parser.add_argument("--output-dir",type=Path,required=True)
    args=parser.parse_args()
    repo,output=args.repo.resolve(),args.output_dir.resolve()
    app=QGuiApplication(sys.argv[:1])
    for night in (False,True):
        dest=output/("dark" if night else "light")
        dest.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="mm-sugar-curve-") as folder:
            work=Path(folder)
            qml=work/"CurveStudy.qml"
            qml.write_text(render_scene(SCENE,repo/"companion-shell"),encoding="utf-8")
            view=QQuickView()
            warnings=EvidenceWarnings()
            view.engine().warnings.connect(warnings.collect)
            view.setInitialProperties({"night":night})
            try:
                view.setSource(QUrl.fromLocalFile(str(qml)))
                if view.status()!=QQuickView.Status.Ready:
                    raise RuntimeError("\n".join(e.toString() for e in view.errors()))
                view.show()
                settle(view,168)
                warnings.verify(dest,"ready")
                report=timing(view)
                report.update(qt=qVersion(),source_commit=subprocess.check_output(
                    ["git","-C",str(repo),"rev-parse","HEAD"],text=True).strip())
                (dest/"timing.json").write_text(json.dumps(report,indent=2)+"\n")
                visuals(view,dest,work)
            finally:
                try:
                    warnings.verify(dest,"captured")
                finally:
                    view.close()
                    view.deleteLater()
                    app.processEvents()

if __name__=="__main__":
    main()
