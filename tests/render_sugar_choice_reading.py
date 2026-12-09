#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Actual ToolChoice on identical Qt; capture the full value and option rows."""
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
from PySide6.QtCore import QEventLoop,QTimer,QPointF,QUrl,Qt,qVersion
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from render_sugar_skin import capture,distribution

SCENE = '''
import QtQuick
import "__SHELL_URI__" as Shell
Rectangle {
    id: root
    width: 720; height: 640
    property bool night: false
    property int controlWidth: 380
    property int popupOverride: 0
    property int calls: 0
    readonly property string selected: String(control.currentValue)
    readonly property bool opened: control.popup.visible
    readonly property bool wrapped: control.contentItem.lineCount > 1
    readonly property real textHeight: control.contentItem.contentHeight
    readonly property real controlHeight: control.height
    readonly property bool clipped: control.contentItem.truncated
    color: fixtureTheme.paper
    Shell.Config {
        id: fixtureTheme
        Component.onCompleted: applyOptions(normalized({
            appearanceMode:root.night?"dark":"light",material:"milk",
            animationsEnabled:true,graphicsQuality:"balanced",textScale:1.3
        }))
    }
    function rtl(value) { control.LayoutMirroring.enabled=value; }
    function selectFirst() { control.currentIndex=0; }
    function selectedGeometry() {
        const list=control.popup.contentItem;
        const row=list.itemAtIndex(control.currentIndex);
        if (!row) return null;
        const text=row.contentItem;
        let seal=null;
        for (const child of row.children)
            if (child.objectName==="toolChoiceSelectionStamp") { seal=child; break; }
        if (!seal) return null;
        return {row_width:row.width,row_height:row.height,
            text_box:[text.x,text.y,text.width,text.height],
            seal_box:[seal.x,seal.y,seal.width,seal.height],seal_visible:seal.visible};
    }
    function replaceModel() {
        control.model=[{id:"new",label:"새로운 장치"},{id:"other",label:"다른 장치"}];
    }
    Text { x:24; y:20; text:"CHOICE / READING"; color:fixtureTheme.berry; font.pixelSize:15 }
    Shell.ToolChoice {
        id: control
        objectName:"studyChoice"
        x:40; y:72; width:root.controlWidth
        popupWidth: root.popupOverride > 0 ? root.popupOverride : width
        theme:fixtureTheme
        label:"네트워크 장치"
        model:[{id:"long",label:"연결 상태를 확인하지 못한 네트워크 장치의 설정을 다시 확인"},
            {id:"short",label:"자동"}]
        onActivated: root.calls++
    }
}
'''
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
    raise RuntimeError("visual target missing: "+name)

def open_popup(view):
    choice=visual_find(view.rootObject(),"studyChoice")
    choice.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyClick(view,Qt.Key.Key_Space)
    if not view.rootObject().property("opened"):
        raise RuntimeError("popup did not open")

def timing(view):
    root=view.rootObject()
    swaps,intervals,inputs,trials=[],[],[],[]
    def frame():
        swaps.append(time.monotonic_ns())
    view.frameSwapped.connect(frame,Qt.ConnectionType.DirectConnection)
    try:
        for _ in range(12):
            root.selectFirst()
            pause(200)
            swaps.clear()
            start=time.monotonic_ns()
            open_popup(view)
            inputs.append((time.monotonic_ns()-start)/1e6)
            pause(220)
            QTest.keyClick(view,Qt.Key.Key_Down)
            before=root.property("calls")
            QTest.keyClick(view,Qt.Key.Key_Return)
            if root.property("selected")!="short" or root.property("calls")!=before+1:
                raise RuntimeError("actual keyboard selection must activate exactly once")
            pause(250)
            values=[(b-a)/1e6 for a,b in zip(swaps,swaps[1:]) if b>a]
            intervals.extend(values)
            trials.append({"frame_swaps":len(swaps),"intervals_ms":values})
    finally:
        view.frameSwapped.disconnect(frame)
    return {"qt":qVersion(),"platform":os.environ.get("QT_QPA_PLATFORM"),
            "backend_requested":os.environ.get("QT_QUICK_BACKEND"),
            "input_dispatch_and_open_readback":distribution(inputs),
            "frame_swapped_intervals":distribution(intervals),"trials":trials,
            "frame_samples_complete":all(t["frame_swaps"]>=2 for t in trials),
            "limitations":"Offscreen Qt callbacks, not GPU timing or physical input."}

def visual(view,dest,work):
    root=view.rootObject()
    root.selectFirst()
    reports={}
    for name,width,rtl in (("wide",380,False),("narrow",180,False),("narrow-rtl",180,True)):
        root.setProperty("controlWidth",width)
        root.rtl(rtl)
        pause(150)
        capture(view,dest/(name+"-closed.png"))
        reports[name]={"control_height":root.property("controlHeight"),
                       "text_height":root.property("textHeight"),"wrapped":root.property("wrapped"),
                       "truncated":root.property("clipped")}
        open_popup(view)
        pause(150)
        capture(view,dest/(name+"-popup.png"))
        QTest.keyClick(view,Qt.Key.Key_Escape)
        pause(100)
    # Same short selected value, narrow popup and real Qt text layout on
    # both revisions; candidate must not hide/overpaint it behind the seal.
    choice=visual_find(root,"studyChoice")
    choice.setProperty("currentIndex",1)
    root.setProperty("popupOverride",72)
    for name,rtl in (("compact-seal",False),("compact-seal-rtl",True)):
        root.rtl(rtl)
        pause(100)
        open_popup(view)
        pause(150)
        capture(view,dest/(name+"-popup.png"))
        # Read the same public QML geometry on both revisions; avoid relying
        # on the binding of a private Qt ListView subclass in PySide.
        geometry=root.selectedGeometry()
        geometry=geometry.toVariant() if hasattr(geometry,"toVariant") else geometry
        if not geometry:
            raise RuntimeError("selected compact option geometry missing")
        reports[name]=geometry
        QTest.keyClick(view,Qt.Key.Key_Escape)
        pause(100)
    root.setProperty("popupOverride",0)
    root.selectFirst()
    root.rtl(False)
    frames=work/"frames"
    frames.mkdir()
    open_popup(view)
    for i in range(12):
        pause(35)
        capture(view,frames/f"{i:05d}.png")
    QTest.keyClick(view,Qt.Key.Key_Down)
    root.replaceModel()
    pause(150)
    reports["popup_visible_after_replacement"]=root.property("opened")
    if root.property("opened"):
        QTest.keyClick(view,Qt.Key.Key_Escape)
    (dest/"geometry.json").write_text(json.dumps(reports,indent=2)+"\n",encoding="utf-8")
    subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-y","-framerate","25",
                    "-i",str(frames/"%05d.png"),"-c:v","libx264","-pix_fmt","yuv420p",
                    str(dest/"choice.mp4")],check=True)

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
        with tempfile.TemporaryDirectory(prefix="mm-choice-reading-") as directory:
            work=Path(directory)
            imports=prepare_imports(work/"imports")
            source=work/"ChoiceStudy.qml"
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
