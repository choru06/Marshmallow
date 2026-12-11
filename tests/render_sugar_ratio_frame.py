#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Paired real production QML: Sugar Ratio Frame. Synthetic services, not physical GPU latency."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
os.environ.setdefault("QT_QUICK_BACKEND","software")
from PySide6.QtCore import QMetaObject, QPointF, QUrl, Qt, qVersion
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickItem, QQuickView
from PySide6.QtTest import QTest
from render_sugar_skin import capture, distribution
from sugar_evidence import find_visual_item

SCENE = '''
import QtQuick
import "__SHELL_URI__" as Shell
Rectangle {
    id: root
    width: 640; height: 1200
    color: paletteObj.paper
    property bool night: false
    property string mode: "width"
    property string lastCopy: ""
    readonly property string resultText: ratio.result.ok ? ratio.result.text : ""
    function setup() {
        paletteObj.applyOptions(paletteObj.normalized({
            appearanceMode: root.night ? "dark" : "light",
            material: "milk", animationsEnabled: true, motionDistance: 12,
            motionStrength: 1, graphicsQuality: "balanced"
        }));
    }
    function resetRatioScroll() { ratio.scroller.contentY = ratio.scroller.originY; }
    Shell.Config { id: paletteObj }
    Text { x: 24; y: 18; text: "RATIO / PIXEL GEOMETRY"; color: paletteObj.berry; font.pixelSize: 16 }
    Shell.RatioTool {
        id: ratio
        x: 24; y: 56; width: 592; height: 1120
        theme: paletteObj; axis: root.mode
        onCopyRequested: value => root.lastCopy=value
    }
}
'''
BINDING_ERROR = re.compile(r"TypeError:|ReferenceError:|Unable to assign|Cannot assign|Binding loop|is not a function|is not defined|Required property .* was not initialized", re.IGNORECASE)


def find(view, name):
    item=find_visual_item(view.rootObject(),name)
    if not item.isVisible() or not item.isEnabled():
        raise RuntimeError("production control unavailable: "+name)
    return item


def click(view,name):
    button=find(view,name)
    point=button.mapToScene(QPointF(button.width()/2,button.height()/2)).toPoint()
    if not (0 <= point.x() < view.width() and 0 <= point.y() < view.height()):
        raise RuntimeError("control outside fixture viewport: "+name)
    QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point,0)


def record(view,dest,action):
    # Real QTest-to-model readback and first frameSwapped after input. A static
    # action may produce only one frame; never invent continuous frame cadence.
    inputs=[]; first_frames=[]; intervals=[]; trials=[]; swaps=[]
    def callback():
        swaps.append(time.monotonic_ns())
    view.frameSwapped.connect(callback,Qt.ConnectionType.DirectConnection)
    try:
        for _ in range(12):
            QTest.qWait(350)
            swaps.clear()
            start=time.monotonic_ns()
            action()
            inputs.append((time.monotonic_ns()-start)/1e6)
            QTest.qWait(400)
            samples=[s for s in swaps if s>=start]
            if samples:
                first_frames.append((samples[0]-start)/1e6)
            delta=[(b-a)/1e6 for a,b in zip(samples,samples[1:]) if b>a]
            intervals.extend(delta)
            trials.append({"frame_swaps":len(samples),"intervals_ms":delta})
    finally:
        view.frameSwapped.disconnect(callback)
    report={"qt":qVersion(),"platform":os.environ.get("QT_QPA_PLATFORM"),
            "backend_requested":os.environ.get("QT_QUICK_BACKEND"),
            "input_dispatch_and_readback":distribution(inputs),
            "first_frame_callback":distribution(first_frames),
            "frame_swapped_intervals":distribution(intervals),
            "first_frame_samples_complete":len(first_frames)==len(inputs),
            "trials":trials,
            "limitations":"Software offscreen; callbacks and QTest readback are not GPU timing or physical input-to-photon."}
    (dest / "timing.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    # Separate actual capture pass; capture cost is not timing evidence.
    frames=dest / "frames"
    frames.mkdir()
    index=0
    stamps=[]
    origin=time.monotonic_ns()
    for _ in range(4):
        action()
        for _ in range(9):
            QTest.qWait(40)
            capture(view,frames / f"{index:05d}.png")
            stamps.append(round((time.monotonic_ns()-origin)/1e6,3))
            index+=1
    subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-y",
                    "-framerate","25","-i",str(frames / "%05d.png"),
                    "-c:v","libx264","-pix_fmt","yuv420p",str(dest / "interaction.mp4")],check=True)
    (dest / "capture-times.json").write_text(json.dumps({"elapsed_ms":stamps,"video_fps":25},indent=2)+"\n")
    import shutil
    shutil.rmtree(frames)


def exercise(view, dest, root):
    root.setup()
    QTest.qWait(400)
    if root.property("resultText") != "1280 × 720":
        raise RuntimeError("default resize result unavailable")
    capture(view, dest / "resize.png")
    root.setProperty("mode","fit")
    if not QMetaObject.invokeMethod(root, "resetRatioScroll"):
        raise RuntimeError("failed to reset ratio scroll position")
    QTest.qWait(250)
    if root.property("resultText") != "1024 × 576":
        raise RuntimeError("fit result changed")
    capture(view,dest / "fit.png")
    root.setProperty("mode","crop")
    if not QMetaObject.invokeMethod(root, "resetRatioScroll"):
        raise RuntimeError("failed to reset ratio scroll position")
    QTest.qWait(250)
    if root.property("resultText") != "1080 × 1080":
        raise RuntimeError("crop result changed")
    capture(view,dest / "crop.png")
    button=find(view,"ratioCopyCropCoordinates")
    button.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    QTest.qWait(150)
    click(view,"ratioCopyCropCoordinates")
    if root.property("lastCopy") != "x=420, y=0, w=1080, h=1080":
        raise RuntimeError("actual coordinate copy changed")
    root.setProperty("mode","width")
    if not QMetaObject.invokeMethod(root, "resetRatioScroll"):
        raise RuntimeError("failed to reset ratio scroll position")
    QTest.qWait(250)
    def action():
        before=root.property("resultText")
        click(view,"rotateRatio")
        expected="1280 × 2276" if before=="1280 × 720" else "1280 × 720"
        if root.property("resultText") != expected:
            raise RuntimeError("actual rotate click did not update result")
    record(view,dest,action)


def prepare(repo, imports):
    pass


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
    for appearance in ("light","dark"):
        dest=output / appearance
        dest.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="mm-sugar-ratio-frame-") as directory:
            work=Path(directory)
            imports=prepare_imports(work / "imports")
            prepare(repo, imports)
            source=work / "Study.qml"
            if SCENE.count("__SHELL_URI__") != 1:
                raise RuntimeError("missing or ambiguous shell URI")
            source.write_text(SCENE.replace("__SHELL_URI__",(repo / "companion-shell").as_uri()),encoding="utf-8")
            view=QQuickView()
            warnings=[]
            def collect(errors):
                warnings.extend(error.toString() for error in errors)
            view.engine().warnings.connect(collect)
            view.engine().addImportPath(str(imports))
            view.setInitialProperties({"night":appearance=="dark"})
            try:
                view.setSource(QUrl.fromLocalFile(str(source)))
                if view.status()!=QQuickView.Status.Ready:
                    raise RuntimeError("\n".join(error.toString() for error in view.errors()))
                view.show()
                QTest.qWait(700)
                exercise(view,dest,view.rootObject())
                (dest / "source.json").write_text(json.dumps({"source_commit":subprocess.check_output(
                    ["git","-C",str(repo),"rev-parse","HEAD"],text=True).strip(),"appearance":appearance},indent=2)+"\n")
            finally:
                failures=[warning for warning in warnings if BINDING_ERROR.search(warning)]
                (dest / "qml-warnings.json").write_text(json.dumps({"warnings":warnings,"binding_errors":failures},ensure_ascii=False,indent=2)+"\n")
                view.close()
                view.deleteLater()
                app.processEvents()
                if failures:
                    raise RuntimeError("Invalid QML bindings:\n"+"\n".join(failures))
    return 0


if __name__=="__main__":
    sys.exit(main())
