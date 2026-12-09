#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Paired real ReferenceBoard contact: Qt callback cadence, not GPU latency."""
import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
os.environ.setdefault("QT_QUICK_BACKEND","software")
from PIL import Image
from PySide6.QtCore import QPoint, QUrl, Qt, qVersion
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest


def distribution(values):
    ordered=sorted(values)
    def percentile(p):
        return ordered[max(0,math.ceil(len(ordered)*p)-1)] if ordered else None
    return {"count":len(ordered),"p50_ms":percentile(.5),"p95_ms":percentile(.95),"samples_ms":values}


def item(window,name):
    pending=[window.contentItem()]
    while pending:
        candidate=pending.pop()
        if candidate.objectName()==name:
            return candidate
        pending.extend(candidate.childItems())
    raise RuntimeError("missing visual item "+name)


def grab(window,path):
    picture=window.grabWindow()
    if picture.isNull() or not picture.save(str(path)):
        raise RuntimeError("capture failed: "+str(path))


def run(window,host,output,work):
    card=item(window,"referenceCard0")
    mouse=Qt.MouseButton.LeftButton
    modifiers=Qt.KeyboardModifier.NoModifier
    def start():
        point=card.mapToScene(card.boundingRect().center())
        return QPoint(round(point.x()),round(point.y()))
    def press(point):
        QTest.mousePress(window,mouse,modifiers,point)
        if not window.property("dragging"):
            raise RuntimeError("real card did not receive contact")
    def release(point):
        QTest.mouseRelease(window,mouse,modifiers,point)
        QTest.qWait(50)
        if window.property("dragging"):
            raise RuntimeError("real card did not release")
    def move(point,delta,frames=None):
        for k in range(1,7):
            QTest.mouseMove(window,point+QPoint(round(delta.x()*k/6),round(delta.y()*k/6)),0)
            QTest.qWait(20 if frames is None else 40)
            if frames is not None: frames()
    initial=host.boardCards[0]
    # Timed contacts alternate direction, keeping the card on screen.
    swaps=[]; inputs=[]; intervals=[]; phases=[]
    def swapped():
        swaps.append(time.monotonic_ns())
    window.frameSwapped.connect(swapped,Qt.ConnectionType.DirectConnection)
    try:
        for trial in range(8):
            sign=1 if trial%2==0 else -1
            point=start()
            delta=QPoint(36*sign,24*sign)
            before=host.boardCards[0]
            swaps.clear()
            t=time.monotonic_ns()
            press(point)
            inputs.append((time.monotonic_ns()-t)/1e6)
            try:
                move(point,delta)
                samples=list(swaps)
                phases.append(len(samples))
                intervals.extend((b-a)/1e6 for a,b in zip(samples,samples[1:]) if b>a)
            finally:
                release(point+delta)
            after=host.boardCards[0]
            if after["revision"]!=before["revision"]+1 or (after["x"]-before["x"])*sign<=0:
                raise RuntimeError("one real contact must commit exactly one move")
    finally:
        window.frameSwapped.disconnect(swapped)
    frames=work/"frames"
    frames.mkdir()
    count=0
    stamps=[]
    origin=time.monotonic_ns()
    def frame():
        nonlocal count
        grab(window,frames/f"{count:05d}.png")
        stamps.append((time.monotonic_ns()-origin)/1e6)
        count+=1
    grab(window,output/"rest.png")
    for _ in range(4):
        frame(); QTest.qWait(40)
    point=start()
    before=host.boardCards[0]
    delta=QPoint(48,32)
    press(point)
    try:
        grab(window,output/"held.png")
        frame()
        move(point,delta,frame)
        grab(window,output/"dragged.png")
    finally:
        release(point+delta)
    grab(window,output/"released.png")
    for _ in range(5):
        frame(); QTest.qWait(40)
    after=host.boardCards[0]
    if after["revision"]!=before["revision"]+1:
        raise RuntimeError("visual pass failed to commit exactly once")
    subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-y","-framerate","25",
                    "-i",str(frames/"%05d.png"),"-c:v","libx264","-pix_fmt","yuv420p",
                    str(output/"reference-contact.mp4")],check=True)
    return {"qt":qVersion(),"input_dispatch_and_readback":distribution(inputs),
            "frame_swapped_intervals":distribution(intervals),"phase_counts":phases,
            "frame_samples_complete":all(n>=2 for n in phases),
            "capture_elapsed_ms":stamps,"video_fps":25,
            "limits":"Offscreen software Qt callback cadence and synthetic input readback, not GPU time or input-to-photon; capture excluded from timing."}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo",type=Path,required=True)
    parser.add_argument("--output-dir",type=Path,required=True)
    args=parser.parse_args()
    repo=args.repo.resolve()
    sys.path.insert(0,str(repo))
    from apps.native.host import make_host,create_engine,dispose_native_host
    QQuickStyle.setStyle("Basic")
    app=QGuiApplication([])
    for dark in (False,True):
        dest=args.output_dir.resolve()/("dark" if dark else "light")
        dest.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="mm-reference-contact-") as directory:
            work=Path(directory)
            # Authored procedural fixture, not a user's file or desktop.
            path=work/"sample.png"
            picture=Image.new("RGB",(320,240))
            picture.paste("#b87589",(0,0,160,120))
            picture.paste("#f4d6c6",(160,0,320,120))
            picture.paste("#9eb8a8",(0,120,160,240))
            picture.paste("#c6b5db",(160,120,320,240))
            picture.save(path)
            host=make_host("reference",board_path=work/"private/boards.sqlite3",dark=dark,
                           reduced_motion=False,appearance_settings={"graphicsQuality":"detail",
                           "graphicsOnBattery":False,"glossStrength":60,"textureStrength":45})
            engine,url=create_engine("reference",host)
            warnings=[]
            engine.warnings.connect(lambda errors:warnings.extend(e.toString() for e in errors))
            engine.load(url)
            if not engine.rootObjects():
                raise RuntimeError(warnings)
            window=engine.rootObjects()[0]
            window.resize(1100,760); window.show(); window.requestActivate()
            QTest.qWait(150)
            try:
                if not host.createBoard("Sugar contact") or not host.importBoardImages(host.activeBoard,[QUrl.fromLocalFile(str(path))]):
                    raise RuntimeError("fixture import failed")
                for _ in range(100):
                    if not host.boardBusy: break
                    QTest.qWait(50)
                if host.boardBusy or len(host.boardCards)!=1:
                    raise RuntimeError("fixture image not ready")
                QTest.qWait(150)
                report=run(window,host,dest,work)
                report.update({"source_commit":subprocess.check_output(
                    ["git","-C",str(repo),"rev-parse","HEAD"],text=True).strip(),
                    "warnings":warnings,"dark":dark})
                (dest/"report.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
                if warnings:
                    raise RuntimeError(warnings)
            finally:
                window.close()
                dispose_native_host(host,engine)
                app.processEvents()


if __name__=="__main__":
    main()
