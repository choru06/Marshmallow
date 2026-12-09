#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Paired production Mascot rendering; fixture dispatch, not input-to-photon."""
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
from sugar_evidence import EvidenceWarnings, render_scene
from render_sugar_skin import capture, distribution

SCENE = '''
import QtQuick
import "__SHELL_URI__" as Shell

Rectangle {
    id: root
    width: 720; height: 400
    property bool night: false
    property int clicks: 0
    readonly property bool celebrating: hero.celebrating || mini.celebrating
    readonly property bool ownsContact: hero.touchOwned
    readonly property bool touching: hero.touching
    readonly property real contactPhase: hero.contactPhase
    readonly property real paintedHeight: hero.bodyScaleY
    readonly property real lift: hero.lift
    color: fixtureTheme.paper
    function pose(phase) {
        hero.refreshMotion();
        mini.refreshMotion();
        hero.cheerPhase = phase;
        mini.cheerPhase = phase;
    }
    function finish(mode) {
        fixtureTheme.highContrast = mode === "contrast";
        fixtureTheme.reduceTransparency = mode === "opaque";
        fixtureTheme.reducedMotion = mode === "reduced";
        fixtureTheme.graphicsQuality = mode === "simple" ? "simple" : "balanced";
        fixtureTheme.textureStrength = mode === "no-texture" ? 0 : 45;
        root.pose(0);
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
    Text {
        x: 32; y: 26
        text: "SUGAR BLOOM / FOAM STUDY"
        color: fixtureTheme.berry; font.pixelSize: 16
    }
    Rectangle {
        x: 32; y: 72; width: 656; height: 240
        radius: 24; color: fixtureTheme.card
        Shell.Mascot {
            id: hero
            x: 120; y: 40; width: 152; height: 120
            theme: fixtureTheme
            interactive: true
        }
        Shell.Mascot {
            id: mini
            x: 408; y: 100; width: 76; height: 60
            theme: fixtureTheme
        }
        Text {
            x: 130; y: 185; text: "2× / material detail"
            color: fixtureTheme.secondary; font.pixelSize: 14
        }
        Text {
            x: 406; y: 185; text: "1× / shell"
            color: fixtureTheme.secondary; font.pixelSize: 14
        }
    }
    Shell.TouchButton {
        x: 260; y: 328; width: 200; height: 48
        theme: fixtureTheme
        text: "축하"
        onClicked: {
            root.clicks++;
            hero.cheer();
            mini.cheer();
        }
    }
}
'''


def click(view):
    root = view.rootObject()
    before = root.property("clicks")
    QTest.mouseClick(view, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, QPoint(360, 352), 0)
    if root.property("clicks") != before + 1 or not root.property("celebrating"):
        raise RuntimeError("fixture press did not start the production mascot animation")


def settled(view):
    root = view.rootObject()
    deadline = time.monotonic() + 4
    while root.property("celebrating") and time.monotonic() < deadline:
        QTest.qWait(10)
    if root.property("celebrating") or abs(root.property("paintedHeight") - 1) > .001:
        raise RuntimeError("mascot did not settle at its neutral pose")


def timing_pass(view):
    root = view.rootObject()
    swaps, intervals, inputs, trials = [], [], [], []
    def callback():
        swaps.append(time.monotonic_ns())
    view.frameSwapped.connect(callback, Qt.ConnectionType.DirectConnection)
    try:
        for _ in range(12):
            root.pose(0)
            QTest.qWait(150)
            swaps.clear()
            start = time.monotonic_ns()
            click(view)
            inputs.append((time.monotonic_ns() - start) / 1e6)
            settled(view)
            sample = list(swaps)
            delta = [(b-a)/1e6 for a,b in zip(sample,sample[1:]) if b>a]
            intervals.extend(delta)
            trials.append({"frame_swaps":len(sample), "intervals_ms":delta})
    finally:
        view.frameSwapped.disconnect(callback)
    return {"qt":qVersion(), "platform":os.environ.get("QT_QPA_PLATFORM"),
            "backend_requested":os.environ.get("QT_QUICK_BACKEND"),
            "input_dispatch_and_animation_readback":distribution(inputs),
            "frame_swapped_intervals":distribution(intervals),
            "frame_samples_complete":all(t["frame_swaps"] >= 2 for t in trials),
            "trials":trials,
            "limitations":"Software offscreen fixture with a real TouchButton and two Mascots. Input dispatch plus state readback, not physical latency or GPU frame time. No grabs during timing."}



# Both source revisions already provide the production contact owner. Use
# identical input coordinates and policy for a like-for-like comparison.
CONTACT_POINT = QPoint(228, 172)


def press_contact(view):
    QTest.mousePress(view, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, CONTACT_POINT, 0)
    if not view.rootObject().property("ownsContact"):
        raise RuntimeError("production mascot did not own the contact")


def release_contact(view):
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton,
                       Qt.KeyboardModifier.NoModifier, CONTACT_POINT, 0)


def wait_contact(view, held):
    root = view.rootObject()
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        if held:
            if root.property("contactPhase") >= .95 and root.property("paintedHeight") < .92:
                return
        elif (not root.property("touching") and not root.property("ownsContact")
              and abs(root.property("paintedHeight") - 1) < .001):
            return
        QTest.qWait(10)
    raise RuntimeError("contact did not reach the requested pose")


def contact_timing(view):
    swaps, inputs, trials = [], [], []
    callback = lambda: swaps.append(time.monotonic_ns())
    view.frameSwapped.connect(callback, Qt.ConnectionType.DirectConnection)
    try:
        for _ in range(6):
            QTest.qWait(150)
            swaps.clear()
            start = time.monotonic_ns()
            try:
                press_contact(view)
                inputs.append((time.monotonic_ns() - start) / 1e6)
                wait_contact(view, True)
            finally:
                release_contact(view)
            wait_contact(view, False)
            sample = list(swaps)
            delta = [(b-a)/1e6 for a,b in zip(sample,sample[1:]) if b>a]
            trials.append({"frame_swaps":len(sample), "intervals_ms":delta})
    finally:
        view.frameSwapped.disconnect(callback)
    return {
        "input_dispatch_and_owner_readback": distribution(inputs),
        "frame_swapped_intervals": distribution([v for t in trials for v in t["intervals_ms"]]),
        "frame_samples_complete": all(t["frame_swaps"] >= 2 for t in trials),
        "trials": trials,
        "limitations": "Offscreen software fixture; not physical input-to-photon or GPU render time."
    }


def contact_visual(view, output, work):
    frames = work / "contact-frames"
    frames.mkdir()
    times = []
    origin = time.monotonic_ns()
    root = view.rootObject()

    def frame(phase):
        capture(view, frames / f"{len(times):05d}.png")
        times.append({"phase": phase, "elapsed_ms": (time.monotonic_ns()-origin)/1e6,
                      "painted_height": root.property("paintedHeight")})

    root.pose(0)
    QTest.qWait(60)
    capture(view, output / "contact-rest.png")
    frame("rest")
    try:
        press_contact(view)
        for _ in range(8):
            QTest.qWait(33)
            frame("press")
        wait_contact(view, True)
        capture(view, output / "contact-held.png")
        frame("held")
    finally:
        release_contact(view)
    for _ in range(18):
        QTest.qWait(33)
        frame("release")
    wait_contact(view, False)
    capture(view, output / "contact-settled.png")
    frame("settled")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-framerate", "30", "-i", str(frames / "%05d.png"),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    str(output / "contact.mp4")], check=True)
    (output / "contact-capture-times.json").write_text(json.dumps({
        "capture_elapsed": times, "video_fps": 30,
        "note": "Fixed playback of actual QML grabs; grab cost is not frame time."
    }, indent=2)+"\n", encoding="utf-8")


def visual_pass(view, output, work):
    root = view.rootObject()
    for name, phase in (("rest",0), ("compressed",-1), ("airborne",1)):
        root.pose(phase)
        QTest.qWait(60)
        if name == "compressed" and root.property("paintedHeight") >= 1:
            raise RuntimeError("compression sample is not compressed")
        if name == "airborne" and root.property("lift") <= 0:
            raise RuntimeError("airborne sample did not lift")
        capture(view, output / (name + ".png"))
    root.pose(0)
    QTest.qWait(60)
    frames = work / "frames"
    frames.mkdir()
    stamps = []
    origin = time.monotonic_ns()
    def frame():
        capture(view, frames / f"{len(stamps):05d}.png")
        stamps.append(round((time.monotonic_ns()-origin)/1e6, 3))
    frame()
    click(view)
    for _ in range(36):
        QTest.qWait(33)
        frame()
    settled(view)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-framerate", "30", "-i", str(frames / "%05d.png"),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    str(output / "celebration.mp4")], check=True)
    (output / "capture-times.json").write_text(json.dumps({
        "capture_elapsed_ms":stamps, "video_fps":30,
        "note":"Fixed playback of actual QML grabs; grab cost is not frame time."
    }, indent=2)+"\n", encoding="utf-8")
    for mode in ("contrast", "opaque", "simple", "no-texture", "reduced"):
        root.finish(mode)
        QTest.qWait(60)
        capture(view, output / (mode + ".png"))
    root.finish("normal")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    repo, output = args.repo.resolve(), args.output_dir.resolve()
    sys.path.insert(0, str(repo / "tests"))
    from qml_fixtures import prepare_imports
    app = QGuiApplication(sys.argv[:1])
    for mode in ("light", "dark"):
        dest = output / mode
        dest.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="mm-sugar-bloom-") as directory:
            work = Path(directory)
            imports = prepare_imports(work / "imports")
            source = work / "BloomStudy.qml"
            source.write_text(render_scene(SCENE, repo / "companion-shell"), encoding="utf-8")
            view = QQuickView()
            warnings = EvidenceWarnings()
            view.engine().warnings.connect(warnings.collect)
            view.engine().addImportPath(str(imports))
            view.setInitialProperties({"night":mode == "dark"})
            try:
                view.setSource(QUrl.fromLocalFile(str(source)))
                if view.status() != QQuickView.Status.Ready:
                    raise RuntimeError("\n".join(e.toString() for e in view.errors()))
                view.show()
                QTest.qWait(700)
                warnings.verify(dest, "ready")
                report = timing_pass(view)
                report["contact"] = contact_timing(view)
                report["source_commit"] = subprocess.check_output(
                    ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
                report["appearance"] = mode
                (dest / "timing.json").write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
                visual_pass(view, dest, work)
                contact_visual(view, dest, work)
            finally:
                warnings.verify(dest, "captured")
                view.close()
                view.deleteLater()
                app.processEvents()
    return 0


if __name__ == "__main__":
    sys.exit(main())
