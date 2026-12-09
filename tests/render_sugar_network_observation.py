#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Actual production network diagnostics, with only synthetic bridge replies."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
os.environ.setdefault("QT_QUICK_BACKEND","software")
from PySide6.QtCore import QObject,QPointF,QEventLoop,QTimer,QUrl,Qt,qVersion
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from render_sugar_skin import capture,distribution

SCENE = '''
import QtQuick
import "__SHELL_URI__" as Shell
Rectangle {
    id: root
    width: 780; height: 650
    property bool night: false
    property int panelWidth: 420
    property var fakeWorker: null
    readonly property bool running: diagnostic.busy
    readonly property string observedConnectivity: diagnostic.snapshot ? diagnostic.snapshot.connectivity : ""
    readonly property string observedResolution: diagnostic.snapshot ? diagnostic.snapshot.resolution : ""
    color: fixtureTheme.paper
    Shell.Config {
        id: fixtureTheme
        Component.onCompleted: applyOptions(normalized({
            appearanceMode:root.night?"dark":"light",material:"milk",
            animationsEnabled:true,graphicsQuality:"balanced",textScale:1.3
        }))
    }
    function complete(connectivity,resolution) {
        fakeWorker.stdout.text=JSON.stringify({ok:true,value:{connectivity:connectivity,resolution:resolution}});
        fakeWorker.stdout.streamFinished();
        fakeWorker.running=false;
        fakeWorker.exited(0,0);
    }
    function highContrast(value) { fixtureTheme.highContrast=value; }
    Text { x:30; y:20; text:"NETWORK / OBSERVED STATE"; color:fixtureTheme.berry; font.pixelSize:15 }
    Rectangle {
        x:30; y:64; width:root.panelWidth+32; height:550
        color:fixtureTheme.card; radius:18
        Shell.NetworkConnectivityCard {
            id: diagnostic
            x:16; y:16; width:root.panelWidth
            requested:true
            theme:fixtureTheme
        }
    }
}
'''
STATES=[("full","resolved"),("portal","unresolved"),("limited","unknown"),("none","unavailable"),("unknown","unknown")]

def pause(ms):
    loop=QEventLoop()
    timer=QTimer()
    timer.setSingleShot(True)
    timer.setTimerType(Qt.TimerType.PreciseTimer)
    timer.timeout.connect(loop.quit)
    timer.start(ms)
    loop.exec()

def visual_find(root,name):
    pending=[root]
    while pending:
        obj=pending.pop()
        if obj.objectName()==name:
            return obj
        pending.extend(obj.childItems())
    return None

def start(view):
    root=view.rootObject()
    button=visual_find(root,"networkConnectivityStart")
    if button is None or not button.isEnabled():
        raise RuntimeError("actual diagnostic action unavailable")
    point=button.mapToScene(QPointF(button.width()/2,button.height()/2)).toPoint()
    QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point,0)
    if not root.property("running"):
        raise RuntimeError("actual click did not start the stub request")

def complete(view,state):
    root=view.rootObject()
    root.complete(*state)
    pause(80)
    if root.property("running") or (root.property("observedConnectivity"),root.property("observedResolution"))!=state:
        raise RuntimeError("synthetic reply failed production validation")

def timing(view):
    swaps,intervals,inputs,trials=[],[],[],[]
    def frame():
        swaps.append(time.monotonic_ns())
    view.frameSwapped.connect(frame,Qt.ConnectionType.DirectConnection)
    try:
        for state in STATES*3:
            pause(250)
            swaps.clear()
            t=time.monotonic_ns()
            start(view)
            inputs.append((time.monotonic_ns()-t)/1e6)
            pause(100)
            complete(view,state)
            pause(300)
            values=[(b-a)/1e6 for a,b in zip(swaps,swaps[1:]) if b>a]
            intervals.extend(values)
            trials.append({"connectivity":state[0],"resolution":state[1],"frame_swaps":len(swaps),"intervals_ms":values})
    finally:
        view.frameSwapped.disconnect(frame)
    return {"qt":qVersion(),"platform":os.environ.get("QT_QPA_PLATFORM"),
            "backend_requested":os.environ.get("QT_QUICK_BACKEND"),
            "input_dispatch_and_request_readback":distribution(inputs),
            "frame_swapped_intervals":distribution(intervals),"trials":trials,
            "frame_samples_complete":all(t["frame_swaps"]>=2 for t in trials),
            "limitations":"Synthetic reply, no external network, software callback cadence, not GPU or physical input latency."}

def visual(view,dest,work):
    root=view.rootObject()
    frames=work/"frames"
    frames.mkdir()
    idx=0
    report=[]
    for state in STATES:
        start(view)
        pause(80)
        capture(view,frames/f"{idx:05d}.png")
        idx+=1
        complete(view,state)
        capture(view,dest/(state[0]+".png"))
        for _ in range(6):
            pause(40)
            capture(view,frames/f"{idx:05d}.png")
            idx+=1
        seals={}
        for name in ("networkConnectivitySeal","networkResolutionSeal"):
            item=visual_find(root,name)
            if item is not None:
                seals[name]={"kind":item.property("kind"),"width":item.width(),"height":item.height()}
                if not item.isVisible() or item.width()!=20 or item.height()!=20:
                    raise RuntimeError("candidate status seal geometry changed")
        report.append({"connectivity":state[0],"resolution":state[1],"seals":seals})
    root.setProperty("panelWidth",240)
    start(view)
    complete(view,("portal","unresolved"))
    capture(view,dest/"narrow.png")
    root.highContrast(True)
    pause(100)
    capture(view,dest/"high-contrast.png")
    (dest/"states.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-y","-framerate","25",
                    "-i",str(frames/"%05d.png"),"-c:v","libx264","-pix_fmt","yuv420p",
                    str(dest/"diagnostic.mp4")],check=True)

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
        with tempfile.TemporaryDirectory(prefix="mm-network-evidence-") as directory:
            work=Path(directory)
            imports=prepare_imports(work/"imports")
            source=work/"NetworkStudy.qml"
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
            root=view.rootObject()
            worker=root.findChild(QObject,"bridgeWorker")
            if worker is None or worker.metaObject().indexOfProperty("sentSignals")<0:
                raise RuntimeError("refusing to run without synthetic bridge worker")
            root.setProperty("fakeWorker",worker)
            try:
                report=timing(view)
                report["source_commit"]=subprocess.check_output(["git","-C",str(repo),"rev-parse","HEAD"],text=True).strip()
                (dest/"timing.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
                visual(view,dest,work)
            finally:
                (dest/"qml-warnings.json").write_text(json.dumps(warnings,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
            if any(marker in m for m in warnings for marker in ("TypeError:","ReferenceError:","Unable to assign","Binding loop")):
                raise RuntimeError("invalid QML binding: "+"\n".join(warnings))
            view.close()
            view.deleteLater()
            app.processEvents()
    return 0
if __name__=="__main__":
    sys.exit(main())
