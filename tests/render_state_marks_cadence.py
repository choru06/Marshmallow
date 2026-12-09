#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Repeat the exact state marks fixture with two event-pump strategies and pose traces."""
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
from PySide6.QtCore import QEventLoop, QTimer, QUrl, Qt, qVersion
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from compare_frame_cadence import distribution, summarize


def precise_wait(ms):
    loop=QEventLoop()
    timer=QTimer()
    timer.setSingleShot(True)
    timer.setTimerType(Qt.TimerType.PreciseTimer)
    timer.timeout.connect(loop.quit)
    timer.start(ms)
    loop.exec()


def measure(view, choose, scheduler):
    root=view.rootObject()
    pump=precise_wait if scheduler=="event-loop" else QTest.qWait
    swaps, pose, trials, inputs=[],[],[],[]
    def frame():
        swaps.append(time.monotonic_ns())
    def position():
        pose.append((time.monotonic_ns(),float(root.property("tracePosition"))))
    view.frameSwapped.connect(frame,Qt.ConnectionType.DirectConnection)
    root.tracePositionChanged.connect(position)
    try:
        for name in ("system","light","dark","system","dark","light")*2:
            pump(450)
            swaps.clear()
            pose.clear()
            start=time.monotonic_ns()
            choose(view,name)
            inputs.append((time.monotonic_ns()-start)/1e6)
            pump(480)
            samples=[s for s in swaps if s>=start]
            trace=[{"t_ms":(t-start)/1e6,"position":value} for t,value in pose if t>=start]
            intervals=[(b-a)/1e6 for a,b in zip(samples,samples[1:])]
            target=int(root.property("traceTarget"))
            settled=float(root.property("tracePosition"))
            if abs(settled-target)>1e-6:
                raise RuntimeError("selection pose did not settle within measurement window")
            final_pose=next((entry["t_ms"] for entry in reversed(trace)
                             if abs(entry["position"]-target)<=1e-6),None)
            trials.append({"selection":name,"frame_swaps":len(samples),"intervals_ms":intervals,
                           "swap_t_ms":[(s-start)/1e6 for s in samples],
                           "pose_changes":trace,"settled_target":target,
                           "last_target_pose_ms":final_pose})
    finally:
        view.frameSwapped.disconnect(frame)
        root.tracePositionChanged.disconnect(position)
    return {"qt":qVersion(),"platform":os.environ.get("QT_QPA_PLATFORM"),
            "backend_requested":os.environ.get("QT_QUICK_BACKEND"),"scheduler":scheduler,
            "frame_samples_complete":all(t["frame_swaps"]>=2 for t in trials),
            "input_dispatch_and_choice_readback":distribution(inputs),
            "trials":trials}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo",type=Path,required=True)
    parser.add_argument("--fixture",type=Path,required=True)
    parser.add_argument("--output-dir",type=Path,required=True)
    args=parser.parse_args()
    repo=args.repo.resolve()
    fixture=args.fixture.resolve()
    sys.path.insert(0,str(fixture/"tests"))
    from render_sugar_state_marks import SCENE, choose
    from sugar_evidence import EvidenceWarnings, render_scene
    from qml_fixtures import prepare_imports
    anchor="    readonly property string selection: segment.current"
    if SCENE.count(anchor)!=1:
        raise RuntimeError("fixed fixture anchor missing")
    scene=SCENE.replace(anchor,anchor+"\n    readonly property real tracePosition: segment.paintedIndex"
                       +"\n    readonly property int traceTarget: segment.chosenIndex")
    app=QGuiApplication(sys.argv[:1])
    for mode in ("light","dark"):
        dest=args.output_dir.resolve()/mode
        dest.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="mm-cadence-") as directory:
            work=Path(directory)
            imports=prepare_imports(work/"imports")
            source=work/"CadenceStudy.qml"
            source.write_text(render_scene(scene,repo/"companion-shell"),encoding="utf-8")
            view=QQuickView()
            warnings=EvidenceWarnings()
            view.engine().warnings.connect(warnings.collect)
            view.engine().addImportPath(str(imports))
            view.setInitialProperties({"night":mode=="dark"})
            view.setSource(QUrl.fromLocalFile(str(source)))
            if view.status()!=QQuickView.Status.Ready:
                raise RuntimeError("\n".join(e.toString() for e in view.errors()))
            view.show()
            precise_wait(700)
            view.rootObject().setup()
            precise_wait(700)
            source_commit=subprocess.check_output(["git","-C",str(repo),"rev-parse","HEAD"],text=True).strip()
            fixture_commit=subprocess.check_output(["git","-C",str(fixture),"rev-parse","HEAD"],text=True).strip()
            try:
                # Each block starts and ends at light. Balanced order controls
                # for warm-up and drift without dropping any callbacks.
                for i,scheduler in enumerate(("qwait","event-loop","event-loop","qwait")):
                    report=measure(view,choose,scheduler)
                    report.update(source_commit=source_commit,fixture_commit=fixture_commit,appearance=mode,
                                  limitations="Software offscreen callback and pose timestamps, not GPU or physical latency.")
                    output=dest/f"{i}-{scheduler}.json"
                    output.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
                    summary=summarize(report)
                    (dest/f"{i}-{scheduler}-summary.json").write_text(json.dumps(summary,indent=2)+"\n",encoding="utf-8")
            finally:
                warnings.verify(dest,"captured")
            view.close()
            view.deleteLater()
            app.processEvents()
    return 0

if __name__=="__main__":
    sys.exit(main())
