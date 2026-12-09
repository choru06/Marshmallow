#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Actual extracted production IME candidate view, synthetic provider only."""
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
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from render_sugar_skin import capture, distribution

SCENE = '''
import QtQuick
import "__SHELL_URI__" as Shell
Rectangle {
    id: root
    width: 660; height: 440
    property bool night: false
    readonly property int cursorIndex: candidateView.activeIndex
    readonly property real consumed: fixtureIme.consumedRevision
    readonly property real scroll: candidateView.contentY
    readonly property bool actionable: fixtureIme.lookupActionable
    property int viewportWidth: 300
    color: fixtureTheme.paper
    Shell.Config {
        id: fixtureTheme
        Component.onCompleted: applyOptions(normalized({
            appearanceMode: root.night ? "dark" : "light", material:"milk",
            animationsEnabled:true, graphicsQuality:"balanced", glossStrength:60
        }))
    }
    Shell.ImeState { id: fixtureIme }
    function setup() { fixtureIme.setEnabled(true); fixtureIme.accept({ready:true}); }
    function publish(rev,cursor) {
        const names=["한글","한강","한겨울","한걸음","한결","한국","한낮","한눈","한동안","한마음","한빛","한숨"];
        fixtureIme.accept({state:{revision:rev,labelRevision:0,label:"한",
            aux:"후보 선택",preedit:"한",auxVisible:true,preeditVisible:true,lookup:true,
            rows:names.map((name,i)=>({index:i,label:String(i+1),text:name})),
            previous:true,following:true,cursor:cursor,rect:[20,20,1,20]}});
    }
    Text { x:30; y:20; text:"IME / CANDIDATE VIEW"; color:fixtureTheme.berry; font.pixelSize:15 }
    Rectangle {
        x:40; y:62; width:root.viewportWidth+20; height:330
        radius:18; color:fixtureTheme.card; border.color:fixtureTheme.stroke
        Shell.ImeCandidateList {
            id: candidateView
            x:10; y:10; width:root.viewportWidth; height:310
            theme: fixtureTheme
            ime: fixtureIme
            ownerOutput:"DP-1"
        }
    }
}
'''

def find_visual(root, name):
    pending=[root]
    matches=[]
    while pending:
        item=pending.pop()
        if item.objectName()==name:
            matches.append(item)
        pending.extend(item.childItems())
    if len(matches)!=1:
        raise RuntimeError(f"Expected one visual {name}; found {len(matches)}")
    return matches[0]

def target(view,index):
    return find_visual(view.rootObject(),f"imeCandidate_{index}")

def ensure_visible(view,index):
    root=view.rootObject()
    item=target(view,index)
    top=item.mapToScene(QPointF(0,0)).y()
    if root.property("cursorIndex")!=index or top<71 or top+item.height()>383:
        raise RuntimeError(f"cursor {index} not inside viewport: top={top}, height={item.height()}")
    return item

def choose(view,index,revision):
    root=view.rootObject()
    item=ensure_visible(view,index)
    if not item.isEnabled() or not root.property("actionable"):
        raise RuntimeError("candidate not actionable")
    point=item.mapToScene(QPointF(item.width()/2,item.height()/2)).toPoint()
    QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point,0)
    if root.property("consumed")!=revision or root.property("actionable"):
        raise RuntimeError("actual click did not consume exactly one lookup")

def timing_pass(view):
    root=view.rootObject()
    samples=[]
    for rev in range(1,13):
        root.publish(rev,0)
        QTest.qWait(80)
        old=target(view,10)
        root.publish(rev,10)
        QTest.qWait(80)
        if target(view,10)!=old:
            raise RuntimeError("cursor-only update recreated actual candidate")
        start=time.monotonic_ns()
        choose(view,10,rev)
        samples.append((time.monotonic_ns()-start)/1e6)
        QTest.qWait(100)
    return {"qt":qVersion(),"platform":os.environ.get("QT_QPA_PLATFORM"),
            "backend_requested":os.environ.get("QT_QUICK_BACKEND"),
            "click_dispatch_and_consumed_readback":distribution(samples),
            "limitations":"Production candidate view with synthetic state, no Fcitx/Wayland, no GPU timing."}

def visual_pass(view,dest,work):
    root=view.rootObject()
    frames=work/"frames"
    frames.mkdir()
    root.publish(30,0)
    QTest.qWait(120)
    capture(view,dest/"first-candidate.png")
    index=0
    for cursor in (0,1,3,5,8,10,11):
        root.publish(30,cursor)
        QTest.qWait(100)
        ensure_visible(view,cursor)
        for _ in range(4):
            capture(view,frames/f"{index:05d}.png")
            index+=1
            QTest.qWait(40)
    capture(view,dest/"last-candidate.png")
    root.setProperty("viewportWidth",184)
    QTest.qWait(120)
    ensure_visible(view,11)
    capture(view,dest/"narrow-candidate.png")
    choose(view,11,30)
    QTest.qWait(100)
    capture(view,dest/"consumed.png")
    subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-y","-framerate","25",
                    "-i",str(frames/"%05d.png"),"-c:v","libx264","-pix_fmt","yuv420p",
                    str(dest/"cursor.mp4")],check=True)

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
        with tempfile.TemporaryDirectory(prefix="mm-ime-candidate-") as directory:
            work=Path(directory)
            imports=prepare_imports(work/"imports")
            source=work/"ImeStudy.qml"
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
            QTest.qWait(700)
            view.rootObject().setup()
            try:
                report=timing_pass(view)
                report["source_commit"]=subprocess.check_output(["git","-C",str(repo),"rev-parse","HEAD"],text=True).strip()
                (dest/"timing.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
                visual_pass(view,dest,work)
            finally:
                (dest/"qml-warnings.json").write_text(json.dumps(warnings,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
            if any(m in message for message in warnings for m in ("TypeError:","ReferenceError:","Unable to assign","Binding loop")):
                raise RuntimeError("invalid QML bindings: "+"\n".join(warnings))
            view.close()
            view.deleteLater()
            app.processEvents()
    return 0

if __name__=="__main__":
    sys.exit(main())
