#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Actual disclosure header layout and input evidence on identical Qt runtime."""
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
from PySide6.QtCore import QEventLoop, QPointF, QTimer, QUrl, Qt, qVersion
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickItem, QQuickView
from PySide6.QtTest import QTest
from render_sugar_skin import capture, distribution

SCENE = '''
import QtQuick
import "__SHELL_URI__" as Shell
import "__SHELL_URI__/templates" as Templates

Rectangle {
    id: root
    width: 800; height: 600
    property bool night: false
    property int cardWidth: 620
    readonly property bool expanded: section.expanded
    color: fixtureTheme.paper
    Shell.Config {
        id: fixtureTheme
        Component.onCompleted: applyOptions(normalized({
            appearanceMode: root.night ? "dark" : "light",
            material:"milk", animationsEnabled:true, reducedMotion:false,
            graphicsQuality:"balanced", glossStrength:60, textScale:1.3
        }))
    }
    function mirror(value) { section.LayoutMirroring.enabled=value; }
    function collapse() { section.expanded=false; }
    Text { x:32; y:20; text:"DISCLOSURE / STATUS COPY"; color:fixtureTheme.berry; font.pixelSize:15 }
    Templates.DisclosureSection {
        id: section
        objectName:"studyDisclosure"
        x:32; y:64; width:root.cardWidth; height:implicitHeight
        theme:fixtureTheme
        title:"장치 상태"
        symbol:"settings"
        summary:"연결 상태를 확인하지 못했습니다"
        Shell.TouchButton {
            objectName:"studyAction"
            theme:fixtureTheme
            text:"다시 확인"
            width:160
        }
    }
}
'''

def pause(ms):
    # A real Qt event loop, not a sequence of qWait's sleep/pump intervals.
    loop=QEventLoop()
    timer=QTimer()
    timer.setSingleShot(True)
    timer.setTimerType(Qt.TimerType.PreciseTimer)
    timer.timeout.connect(loop.quit)
    timer.start(ms)
    loop.exec()

def item(view,name):
    obj=view.rootObject().findChild(QQuickItem,name)
    if obj is None:
        raise RuntimeError("missing actual control: "+name)
    return obj

def click(view):
    root=view.rootObject()
    header=item(view,"disclosureHeader")
    before=root.property("expanded")
    point=header.mapToScene(QPointF(header.width()/2,header.height()/2)).toPoint()
    QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point,0)
    if root.property("expanded")==before:
        raise RuntimeError("header click did not toggle the actual disclosure")

def geometry(view):
    header=item(view,"disclosureHeader")
    report={"width":header.width(),"height":header.height(),"parts":{}}
    for name in ("disclosureTitle","disclosureSummary","disclosureChevron"):
        child=item(view,name)
        pos=child.mapToItem(header,QPointF(0,0))
        report["parts"][name]={"x":pos.x(),"y":pos.y(),"width":child.width(),
                               "height":child.height(),"truncated":bool(child.property("truncated"))}
    return report

def timing_pass(view):
    swaps, intervals, samples, trials=[],[],[],[]
    def frame():
        swaps.append(time.monotonic_ns())
    view.frameSwapped.connect(frame,Qt.ConnectionType.DirectConnection)
    try:
        for _ in range(16):
            pause(500)
            swaps.clear()
            start=time.monotonic_ns()
            click(view)
            samples.append((time.monotonic_ns()-start)/1e6)
            pause(500)
            delta=[(b-a)/1e6 for a,b in zip(swaps,swaps[1:]) if b>a]
            intervals.extend(delta)
            trials.append({"expanded":view.rootObject().property("expanded"),"frame_swaps":len(swaps),"intervals_ms":delta})
    finally:
        view.frameSwapped.disconnect(frame)
    return {"qt":qVersion(),"platform":os.environ.get("QT_QPA_PLATFORM"),
            "backend_requested":os.environ.get("QT_QUICK_BACKEND"),
            "input_dispatch_and_toggle_readback":distribution(samples),
            "frame_swapped_intervals":distribution(intervals),
            "frame_samples_complete":all(t["frame_swaps"]>=2 for t in trials),
            "trials":trials,
            "limitations":"Software offscreen callback cadence; no GPU render or physical input-to-photon."}

def visual_pass(view,dest,work):
    root=view.rootObject()
    reports={}
    for name,width,rtl in (("wide",620,False),("narrow",220,False),("narrow-rtl",220,True)):
        root.setProperty("cardWidth",width)
        root.mirror(rtl)
        pause(100)
        reports[name]=geometry(view)
        capture(view,dest/(name+".png"))
        section=item(view,"studyDisclosure")
        if section.property("stackedHeader") is not None:
            g=reports[name]
            for part in g["parts"].values():
                if (part["x"]< -1 or part["y"]< -1 or part["x"]+part["width"]>g["width"]+1
                        or part["y"]+part["height"]>g["height"]+1 or part["truncated"]):
                    raise RuntimeError("candidate header copy or shape exceeds the action bounds")
    root.mirror(False)
    root.setProperty("cardWidth",220)
    pause(100)
    frames=work/"frames"
    frames.mkdir()
    i=0
    for phase in (True,False):
        if root.property("expanded")!=phase:
            click(view)
        for _ in range(12):
            capture(view,frames/f"{i:05d}.png")
            i+=1
            pause(35)
    click(view)
    pause(500)
    action=item(view,"studyAction")
    action.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    root.collapse()
    pause(100)
    reports["external_close_header_focus"]=item(view,"disclosureHeader").hasActiveFocus()
    (dest/"geometry.json").write_text(json.dumps(reports,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-y","-framerate","25",
                    "-i",str(frames/"%05d.png"),"-c:v","libx264","-pix_fmt","yuv420p",
                    str(dest/"disclosure.mp4")],check=True)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo",type=Path,required=True)
    parser.add_argument("--output-dir",type=Path,required=True)
    args=parser.parse_args()
    repo=args.repo.resolve()
    sys.path.insert(0,str(repo/"tests"))
    from qml_fixtures import prepare_imports
    app=QGuiApplication(sys.argv[:1])
    for mode in ("light","dark"):
        dest=args.output_dir.resolve()/mode
        dest.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="mm-disclosure-evidence-") as directory:
            work=Path(directory)
            imports=prepare_imports(work/"imports")
            source=work/"DisclosureStudy.qml"
            source.write_text(SCENE.replace("__SHELL_URI__",(repo/"companion-shell").as_uri()),encoding="utf-8")
            view=QQuickView()
            warnings=[]
            view.engine().warnings.connect(lambda errors:warnings.extend(e.toString() for e in errors))
            view.engine().addImportPath(str(imports))
            view.setInitialProperties({"night":mode=="dark"})
            view.setSource(QUrl.fromLocalFile(str(source)))
            if view.status()!=QQuickView.Status.Ready:
                raise RuntimeError("\n".join(e.toString() for e in view.errors()))
            view.show()
            pause(700)
            try:
                report=timing_pass(view)
                report["source_commit"]=subprocess.check_output(["git","-C",str(repo),"rev-parse","HEAD"],text=True).strip()
                (dest/"timing.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
                visual_pass(view,dest,work)
            finally:
                (dest/"qml-warnings.json").write_text(json.dumps(warnings,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
            if any(marker in message for message in warnings for marker in
                   ("TypeError:","ReferenceError:","Unable to assign","Binding loop","Cannot assign")):
                raise RuntimeError("invalid QML binding in evidence: "+"\n".join(warnings))
            view.close()
            view.deleteLater()
            app.processEvents()
    return 0

if __name__=="__main__":
    sys.exit(main())
