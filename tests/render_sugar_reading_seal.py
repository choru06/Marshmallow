#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Paired actual production ToastCard evidence with a synthetic notification."""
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
from PySide6.QtCore import QObject, QPoint, QPointF, QUrl, Qt, qVersion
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
    width: 720; height: 440
    color: fixtureTheme.paper
    property bool night: false
    property bool held: false
    property int timeout: 60000
    property int closed: 0
    property int invoked: 0
    readonly property bool closing: loader.item ? loader.item.dismissing : false
    function resetCard() {
        loader.active = false;
        root.held = false;
        root.timeout = 60000;
        loader.active = true;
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
        id: fixtureCenter
        property var list: []
        property var arrivalOrder: ({1:1})
        property var readOrder: null
        function iconFor(note) { return ""; }
        function clean(text) { return text || ""; }
    }
    Text {
        x: 30; y: 22; text: "NOTIFICATION / READING WINDOW"
        color: fixtureTheme.berry; font.pixelSize: 15
    }
    Loader {
        id: loader
        x: 140; y: 92; width: 440
        sourceComponent: Shell.ToastCard {
            width: loader.width
            height: implicitHeight
            theme: fixtureTheme; center: fixtureCenter; floating: true
            expiryPaused: root.held
            when: "방금"
            note: ({id:1, urgency:1, appName:"마시멜로", summary:"작업을 저장했습니다",
                body:"읽기 중에는 자동으로 닫히지 않습니다.", image:"", expireTimeout:root.timeout,
                actions:[{identifier:"default", text:"열기", invoke:()=>root.invoked++}]})
            onCloseRequested: root.closed++
        }
    }
}
'''


def target(view, name):
    item = view.rootObject().findChild(QQuickItem, name)
    if item is None or not item.isVisible() or not item.isEnabled():
        raise RuntimeError("missing active control: " + name)
    return item


def timer(view):
    item = view.rootObject().findChild(QObject, "notificationExpiry")
    if item is None:
        raise RuntimeError("missing production expiry timer")
    return item


def expect_running(view, value):
    if bool(timer(view).property("running")) != value:
        raise RuntimeError("unexpected production timer state")


def reset(view):
    QTest.mouseMove(view, QPoint(20, 20), 0)
    view.rootObject().resetCard()
    QTest.qWait(600)
    expect_running(view, True)


def close_pointer(view):
    root = view.rootObject()
    button = target(view, "notificationClose")
    point = button.mapToScene(QPointF(button.width()/2, button.height()/2)).toPoint()
    before = root.property("closed")
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point, 0)
    if not root.property("closing") and root.property("closed") != before + 1:
        raise RuntimeError("close action did not reach production departure")
    return before


def timing_pass(view):
    swaps, intervals, inputs, trials = [], [], [], []
    def callback():
        swaps.append(time.monotonic_ns())
    view.frameSwapped.connect(callback, Qt.ConnectionType.DirectConnection)
    try:
        for _ in range(12):
            reset(view)
            swaps.clear()
            start = time.monotonic_ns()
            before = close_pointer(view)
            inputs.append((time.monotonic_ns()-start)/1e6)
            QTest.qWait(900)
            if view.rootObject().property("closed") != before + 1:
                raise RuntimeError("pointer close did not report exactly once")
            delta = [(b-a)/1e6 for a,b in zip(swaps,swaps[1:]) if b>a]
            intervals.extend(delta)
            trials.append({"frame_swaps":len(swaps),"intervals_ms":delta})
    finally:
        view.frameSwapped.disconnect(callback)
    return {"qt":qVersion(),"platform":os.environ.get("QT_QPA_PLATFORM"),
            "backend_requested":os.environ.get("QT_QUICK_BACKEND"),
            "input_dispatch_and_close_readback":distribution(inputs),
            "frame_swapped_intervals":distribution(intervals),
            "frame_samples_complete":all(t["frame_swaps"] >= 2 for t in trials),
            "trials":trials,
            "limitations":"Offscreen synthetic notification, not GPU render time or physical input-to-photon."}


def visual_pass(view, output, work):
    root = view.rootObject()
    reset(view)
    capture(view, output / "reading.png")
    root.setProperty("held", True)
    QTest.qWait(80)
    expect_running(view, False)
    capture(view, output / "held.png")
    root.setProperty("held", False)
    root.setProperty("timeout", 0)
    QTest.qWait(80)
    expect_running(view, False)
    capture(view, output / "manual.png")
    root.setProperty("timeout", 60000)
    QTest.qWait(80)
    expect_running(view, True)
    surface = target(view, "notificationSurface")
    surface.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    QTest.qWait(80)
    expect_running(view, False)
    capture(view, output / "keyboard-held.png")
    before = root.property("closed")
    QTest.keyClick(view, Qt.Key.Key_Delete, Qt.KeyboardModifier.ControlModifier)
    # Baseline's modified Delete handling may report immediately. Reset before
    # the paired unmodified Delete so its capture is comparable.
    modified_delta = root.property("closed") - before
    reset(view)
    target(view, "notificationSurface").forceActiveFocus(Qt.FocusReason.TabFocusReason)
    QTest.qWait(80)
    before = root.property("closed")
    QTest.keyClick(view, Qt.Key.Key_Delete)
    QTest.qWait(900)
    if root.property("closed") != before + 1:
        raise RuntimeError("unmodified Delete did not report exactly once")
    (output / "keyboard.json").write_text(json.dumps({
        "modified_delete_immediate_close_delta":modified_delta,
        "unmodified_delete_close_delta":root.property("closed")-before
    },indent=2)+"\n",encoding="utf-8")
    reset(view)
    frames=work / "frames"
    frames.mkdir()
    index=0
    stamps=[]
    start=time.monotonic_ns()
    def frame():
        nonlocal index
        capture(view, frames / f"{index:05d}.png")
        stamps.append(round((time.monotonic_ns()-start)/1e6,3))
        index+=1
    frame()
    root.setProperty("held",True)
    for _ in range(6):
        QTest.qWait(40)
        frame()
    root.setProperty("held",False)
    before=close_pointer(view)
    for _ in range(22):
        QTest.qWait(40)
        frame()
    if root.property("closed") != before+1:
        raise RuntimeError("recorded close did not report once")
    subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-y",
                    "-framerate","25","-i",str(frames / "%05d.png"),
                    "-c:v","libx264","-pix_fmt","yuv420p",str(output / "reading.mp4")],check=True)
    (output / "capture-times.json").write_text(json.dumps({
        "capture_elapsed_ms":stamps,"video_fps":25,
        "note":"QML grabs with fixed playback sampling; capture overhead is not frame time."
    },indent=2)+"\n",encoding="utf-8")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo",type=Path,required=True)
    parser.add_argument("--output-dir",type=Path,required=True)
    args=parser.parse_args()
    repo=args.repo.resolve()
    output=args.output_dir.resolve()
    sys.path.insert(0,str(repo / "tests"))
    from qml_fixtures import prepare_imports
    app=QGuiApplication(sys.argv[:1])
    for mode in ("light","dark"):
        dest=output / mode
        dest.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="mm-reading-seal-") as directory:
            work=Path(directory)
            imports=prepare_imports(work / "imports")
            source=work / "ReadingStudy.qml"
            source.write_text(render_scene(SCENE, repo / "companion-shell"),encoding="utf-8")
            view=QQuickView()
            warnings = EvidenceWarnings()
            view.engine().warnings.connect(warnings.collect)
            view.engine().addImportPath(str(imports))
            view.setInitialProperties({"night":mode=="dark"})
            view.setSource(QUrl.fromLocalFile(str(source)))
            if view.status()!=QQuickView.Status.Ready:
                raise RuntimeError("\n".join(e.toString() for e in view.errors()))
            view.show()
            QTest.qWait(700)
            warnings.verify(dest, "ready")
            report=timing_pass(view)
            report["source_commit"]=subprocess.check_output(["git","-C",str(repo),"rev-parse","HEAD"],text=True).strip()
            report["appearance"]=mode
            (dest / "timing.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
            try:
                visual_pass(view,dest,work)
            finally:
                warnings.verify(dest, "captured")
            view.close()
            view.deleteLater()
            app.processEvents()
            print(f"{mode}: {report['frame_swapped_intervals']['samples']} frame intervals",flush=True)
    return 0


if __name__=="__main__":
    sys.exit(main())
