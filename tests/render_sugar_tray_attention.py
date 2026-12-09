#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Paired actual tray QML; validate state, key isolation and geometry."""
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
from render_sugar_skin import capture, distribution
from qml_visual_lookup import active_target, visual_match

SCENE = '''
import QtQuick
import "__SHELL_URI__" as Shell

Rectangle {
    id: root
    width: 940; height: 660
    color: fixtureTheme.paper
    property bool night: false
    property int panelWidth: 380
    readonly property int activationCount: first.activations
    readonly property int scrollCount: first.scrollCalls
    readonly property int attentionCount: tray.attentionCount
    readonly property bool firstIsAttention: tray.shown.length > 0 && tray.shown[0] === first
    function attention(value) { first.status = value ? 2 : 1; }
    function setNarrow(value) { panelWidth = value ? 184 : 380; }
    Shell.Config {
        id: fixtureTheme
        Component.onCompleted: applyOptions(normalized({
            appearanceMode: root.night ? "dark" : "light",
            material: "milk", animationsEnabled: true, reducedMotion: false,
            graphicsQuality: "balanced", glossStrength: 60
        }))
    }
    QtObject { id: fixturePanel }
    QtObject {
        id: first
        objectName: "first"
        property string title: "작업 앱"
        property string icon: ""
        property int status: 1
        property bool onlyMenu: false
        property bool hasMenu: true
        property int activations: 0
        property int scrollCalls: 0
        function activate() { activations++; }
        function secondaryActivate() {}
        function scroll(delta, horizontal) { scrollCalls++; }
        function display(window, x, y) {}
    }
    QtObject {
        id: second
        objectName: "second"
        property string title: "음악"
        property string icon: ""
        property int status: 1
        property bool onlyMenu: false
        property bool hasMenu: false
        function activate() {}
    }
    Text {
        x: 24; y: 20; text: "TRAY / ATTENTION AND ACTIONS"
        color: fixtureTheme.berry; font.pixelSize: 15
    }
    Rectangle {
        x: 40; y: 64; width: root.panelWidth + 32; height: 570
        radius: 24; color: fixtureTheme.card
        Shell.TrayCollectionContent {
            id: tray
            x: 16; y: 16; width: root.panelWidth
            theme: fixtureTheme
            panelWindow: fixturePanel
            entries: [second, first]
        }
    }
}
'''

def target(view, name):
    scope = view.rootObject()
    if name.startswith("trayScroll"):
        # Every row owns scroll controls, including closed details. Resolve
        # the fixture's unique app action first, then stay inside that row.
        scope = active_target(scope, "trayActivate-first").parentItem().parentItem()
    return active_target(scope, name)

def click(view, name):
    item = target(view, name)
    point = item.mapToScene(QPointF(item.width()/2, item.height()/2)).toPoint()
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point, 0)

def verify_state(view):
    root = view.rootObject()
    if root.property("attentionCount") != 1 or not root.property("firstIsAttention"):
        raise RuntimeError("actual attention state did not reorder the row")

def timing_pass(view):
    root = view.rootObject()
    swaps, intervals, inputs, trials = [], [], [], []
    def callback():
        swaps.append(time.monotonic_ns())
    view.frameSwapped.connect(callback, Qt.ConnectionType.DirectConnection)
    try:
        for _ in range(12):
            root.attention(False)
            QTest.qWait(450)
            root.attention(True)
            verify_state(view)
            QTest.qWait(60)
            swaps.clear()
            before = root.property("activationCount")
            started = time.monotonic_ns()
            click(view,"trayActivate-first")
            inputs.append((time.monotonic_ns()-started)/1e6)
            if root.property("activationCount") != before+1:
                raise RuntimeError("click must activate exactly one live object")
            QTest.qWait(480)
            delta=[(b-a)/1e6 for a,b in zip(swaps,swaps[1:]) if b>a]
            intervals.extend(delta)
            trials.append({"frame_swaps":len(swaps),"intervals_ms":delta})
    finally:
        view.frameSwapped.disconnect(callback)
    return {"qt":qVersion(),"platform":os.environ.get("QT_QPA_PLATFORM"),
            "backend_requested":os.environ.get("QT_QUICK_BACKEND"),
            "input_dispatch_and_activation_readback":distribution(inputs),
            "frame_swapped_intervals":distribution(intervals),
            "frame_samples_complete":all(t["frame_swaps"] >= 2 for t in trials),
            "trials":trials,
            "limitations":"Offscreen QML synthetic tray, not GPU render time or input-to-photon."}

def visual_pass(view, output, work):
    root = view.rootObject()
    root.attention(False)
    QTest.qWait(100)
    capture(view,output/"normal.png")
    frames=work/"frames"; frames.mkdir()
    index=0
    times=[]
    origin=time.monotonic_ns()
    def frame():
        nonlocal index
        capture(view,frames/f"{index:05d}.png")
        times.append(round((time.monotonic_ns()-origin)/1e6,3))
        index+=1
    frame()
    root.attention(True)
    verify_state(view)
    for _ in range(12):
        QTest.qWait(40)
        frame()
    capture(view,output/"attention.png")
    click(view,"trayDetails-first")
    QTest.qWait(150)
    capture(view,output/"wide-details.png")
    root.setNarrow(True)
    QTest.qWait(150)
    capture(view,output/"narrow-details.png")
    grid_item=visual_match(target(view,"trayScrollLeft").parentItem(),"trayScrollControls")
    geometry={}
    for name in ("trayScrollDown","trayScrollUp","trayScrollLeft","trayScrollRight"):
        control=target(view,name)
        geometry[name]={"width":control.width(),"height":control.height(),
                        "right":control.mapToScene(QPointF(control.width(),0)).x()}
    if grid_item is not None:
        for name, bounds in geometry.items():
            if bounds["width"] < 48 or bounds["height"] < 48 or bounds["right"] > 241:
                raise RuntimeError("candidate scroll target exceeds geometry contract: " + name)
    before=root.property("scrollCount")
    target(view,"trayScrollLeft").forceActiveFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyClick(view,Qt.Key.Key_Return)
    if root.property("scrollCount") != before+1:
        raise RuntimeError("keyboard scroll target failed")
    (output/"geometry.json").write_text(json.dumps({
        "available_width":184,"right_edge":240,
        "adaptive_grid":grid_item is not None,
        "controls":geometry,"keyboard_scroll_delta":root.property("scrollCount")-before
    },indent=2)+"\n",encoding="utf-8")
    for _ in range(8):
        QTest.qWait(40)
        frame()
    subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-y","-framerate","25",
                    "-i",str(frames/"%05d.png"),"-c:v","libx264","-pix_fmt","yuv420p",
                    str(output/"attention.mp4")],check=True)
    (output/"capture-times.json").write_text(json.dumps({
        "capture_elapsed_ms":times,"video_fps":25,
        "note":"Actual QML grabs; not frame timing."
    },indent=2)+"\n",encoding="utf-8")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo",type=Path,required=True)
    parser.add_argument("--output-dir",type=Path,required=True)
    args=parser.parse_args()
    repo=args.repo.resolve()
    output=args.output_dir.resolve()
    sys.path.insert(0,str(repo/"tests"))
    from qml_fixtures import prepare_imports
    app=QGuiApplication(sys.argv[:1])
    for mode in ("light","dark"):
        dest=output/mode
        dest.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="mm-tray-evidence-") as directory:
            work=Path(directory)
            imports=prepare_imports(work/"imports")
            source=work/"TrayStudy.qml"
            source.write_text(SCENE.replace("__SHELL_URI__",(repo/"companion-shell").as_uri()),encoding="utf-8")
            view=QQuickView()
            warnings = []
            view.engine().warnings.connect(lambda errors: warnings.extend(error.toString() for error in errors))
            view.engine().addImportPath(str(imports))
            view.setInitialProperties({"night":mode=="dark"})
            view.setSource(QUrl.fromLocalFile(str(source)))
            if view.status()!=QQuickView.Status.Ready:
                raise RuntimeError("\n".join(e.toString() for e in view.errors()))
            view.show()
            QTest.qWait(700)
            try:
                report=timing_pass(view)
                report["source_commit"]=subprocess.check_output(["git","-C",str(repo),"rev-parse","HEAD"],text=True).strip()
                report["appearance"]=mode
                (dest/"timing.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
                visual_pass(view,dest,work)
            finally:
                (dest/"qml-warnings.json").write_text(json.dumps(warnings,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
            if any(marker in message for message in warnings for marker in
                   ("TypeError:", "ReferenceError:", "Unable to assign", "Binding loop")):
                raise RuntimeError("invalid QML binding in evidence: " + "\n".join(warnings))
            view.close()
            view.deleteLater()
            app.processEvents()
            print(f"{mode}: {report['frame_swapped_intervals']['samples']} frame intervals",flush=True)
    return 0

if __name__=="__main__":
    sys.exit(main())
