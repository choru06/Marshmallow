#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Paired offscreen captures of the actual Mascot, with separate timing pass."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from render_sugar_skin import (
    QGuiApplication, QQuickView, QTest, QUrl, QPoint, Qt, qVersion,
    capture, distribution,
)
from PySide6.QtCore import QMetaObject
from sugar_evidence import EvidenceWarnings, render_scene


SCENE = '''
import QtQuick
import "__SHELL_URI__" as Shell

Rectangle {
    id: root
    width: 720
    height: 360
    property bool night: false
    property bool reduced: false
    property bool candidate: false
    readonly property bool interactiveFixture: root.candidate && character["interactive"] === true
    readonly property bool ownsContact: root.candidate && character["touchOwned"] === true
    readonly property bool celebrating: character.celebrating
    readonly property real poseX: character.bodyScaleX
    readonly property real poseY: character.bodyScaleY
    readonly property real lift: character.lift
    color: fixtureTheme.paper

    function triggerCheer() { character.cheer(); }

    Shell.Config {
        id: fixtureTheme
        Component.onCompleted: applyOptions(normalized({
            appearanceMode: root.night ? "dark" : "light",
            material: "milk", animationsEnabled: true, reducedMotion: root.reduced,
            motionBase: "house", motionDessert: "marshmallow",
            motionStrength: 1, motionDistance: 12, graphicsQuality: "balanced",
            glossStrength: 60, textureStrength: 45
        }))
    }
    Text {
        x: 36; y: 26
        text: "SUGAR SOUFFLÉ / CONTACT STUDY"
        color: fixtureTheme.berry; font.pixelSize: 15
    }
    Text {
        x: 36; y: 57
        text: "마시멜로의 압축과 복원"
        color: fixtureTheme.ink; font.pixelSize: 28
        font.family: fixtureTheme.fontFamily
    }
    Rectangle {
        x: 36; y: 123; width: 294; height: 145
        radius: fixtureTheme.radius
        color: fixtureTheme.card; border.color: fixtureTheme.stroke
        Text {
            x: 18; y: 13; text: "오늘"
            color: fixtureTheme.secondary; font.pixelSize: 14
        }
        Text {
            x: 18; y: 41; text: "18:30"
            color: fixtureTheme.ink; font.pixelSize: 40
        }
        Text {
            x: 18; y: 101; text: "12월 9일 수요일"
            color: fixtureTheme.secondary; font.pixelSize: 14
        }
        Shell.Mascot {
            x: 196; y: 44; width: 76; height: 60
            theme: fixtureTheme
        }
    }
    Shell.Mascot {
        id: character
        x: 440; y: 137; width: 152; height: 120
        theme: fixtureTheme
        // The baseline component has no interactive property. Dynamic
        // access is used only in the candidate, keeping one paired scene.
        Component.onCompleted: if (root.candidate) character["interactive"] = true
    }
    Text {
        x: 36; y: 294
        text: "실제 QML 마스코트 · 왼쪽 원래 크기 / 오른쪽 2배 확대"
        color: fixtureTheme.secondary; font.pixelSize: 15
        font.family: fixtureTheme.fontFamily
    }
}
'''

POINT = QPoint(516, 197)


def press(view):
    QTest.mousePress(view, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, POINT, 0)


def release(view):
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton,
                       Qt.KeyboardModifier.NoModifier, POINT, 0)


def check_hold(root, candidate, reduced):
    if bool(root.property("ownsContact")) != candidate:
        raise RuntimeError("unexpected press ownership")
    y = root.property("poseY")
    if candidate and not reduced:
        if not 0.86 - 1e-6 <= y < 0.92:
            raise RuntimeError(f"held foam did not compress: {y}")
    elif abs(y - 1) > 1e-6:
        raise RuntimeError(f"passive or reduced-motion geometry changed: {y}")


def check_rest(root):
    if (root.property("ownsContact") or root.property("celebrating")
            or abs(root.property("poseY") - 1) > 1e-6
            or abs(root.property("poseX") - 1) > 1e-6
            or abs(root.property("lift")) > 1e-6):
        raise RuntimeError("mascot did not settle")


def cheer(root):
    if not QMetaObject.invokeMethod(root, "triggerCheer", Qt.ConnectionType.DirectConnection):
        raise RuntimeError("cannot invoke production cheer")


def timing_pass(view, candidate, reduced):
    root = view.rootObject()
    swaps, input_ms, trials = [], [], []
    callback = lambda: swaps.append(time.monotonic_ns())
    view.frameSwapped.connect(callback, Qt.ConnectionType.DirectConnection)

    def sample(name):
        intervals = [(b - a) / 1e6 for a, b in zip(swaps, swaps[1:]) if b > a]
        trials.append({"phase": name, "frame_swaps": len(swaps), "intervals_ms": intervals})
        swaps.clear()

    try:
        for _ in range(6):
            QTest.qWait(350)
            swaps.clear()
            start = time.monotonic_ns()
            press(view)
            owned = root.property("ownsContact")
            if candidate:
                if not owned:
                    raise RuntimeError("input was not delivered to candidate")
                input_ms.append((time.monotonic_ns() - start) / 1e6)
            QTest.qWait(240)
            check_hold(root, candidate, reduced)
            sample("press")
            release(view)
            QTest.qWait(700)
            check_rest(root)
            sample("release")
            cheer(root)
            QTest.qWait(1000)
            check_rest(root)
            sample("cheer")
    finally:
        view.frameSwapped.disconnect(callback)

    intervals = {}
    for phase in ("press", "release", "cheer"):
        intervals[phase] = distribution([
            value for trial in trials if trial["phase"] == phase
            for value in trial["intervals_ms"]
        ])
    return {
        "qt": qVersion(),
        "input_dispatch_and_owner_readback": distribution(input_ms) if candidate else None,
        "frame_swapped_intervals": intervals,
        "trials": trials,
        "limitations": ("Offscreen software fixture. Input samples are dispatch plus "
                        "ownership readback, not input-to-photon. Baseline has no input owner. "
                        "Frame swaps are not GPU render time; stationary phases may have no samples."),
    }


def visual_pass(view, dest, work, candidate, reduced):
    root = view.rootObject()
    frames = work / "frames"
    frames.mkdir()
    times = []
    origin = time.monotonic_ns()

    def frame(phase):
        capture(view, frames / f"{len(times):05d}.png")
        times.append({"phase": phase, "elapsed_ms": (time.monotonic_ns() - origin) / 1e6,
                      "scale_y": root.property("poseY"), "lift": root.property("lift")})

    capture(view, dest / "rest.png")
    frame("rest")
    press(view)
    for _ in range(8):
        QTest.qWait(40)
        frame("press")
    check_hold(root, candidate, reduced)
    capture(view, dest / "held.png")
    release(view)
    for _ in range(18):
        QTest.qWait(40)
        frame("release")
    check_rest(root)
    cheer(root)
    for _ in range(26):
        QTest.qWait(40)
        frame("cheer")
    check_rest(root)
    capture(view, dest / "settled.png")
    subprocess.run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-framerate", "25",
        "-i", str(frames / "%05d.png"), "-c:v", "libx264", "-pix_fmt", "yuv420p",
        str(dest / "contact-and-landing.mp4"),
    ], check=True)
    (dest / "capture-times.json").write_text(json.dumps({
        "samples": times, "video_fps": 25,
        "note": "Playback of actual QML grabs; separate from timing pass.",
    }, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--candidate", action="store_true")
    args = parser.parse_args()
    repo = args.repo.resolve()
    sys.path.insert(0, str(repo / "tests"))
    from qml_fixtures import prepare_imports

    app = QGuiApplication(sys.argv[:1])
    for mode, night, reduced in (("light", False, False), ("dark", True, False),
                                  ("reduced", False, True)):
        dest = args.output_dir.resolve() / mode
        dest.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="mm-souffle-") as directory:
            work = Path(directory)
            imports = prepare_imports(work / "imports")
            scene = work / "Souffle.qml"
            scene.write_text(render_scene(SCENE, repo / "companion-shell"), encoding="utf-8")
            view = QQuickView()
            warnings = EvidenceWarnings()
            view.engine().warnings.connect(warnings.collect)
            view.engine().addImportPath(str(imports))
            view.setInitialProperties({"night": night, "reduced": reduced, "candidate": args.candidate})
            try:
                view.setSource(QUrl.fromLocalFile(str(scene)))
                if view.status() != QQuickView.Status.Ready:
                    raise RuntimeError("\n".join(e.toString() for e in view.errors()))
                view.show()
                QTest.qWait(700)
                warnings.verify(dest, "ready")
                if bool(view.rootObject().property("interactiveFixture")) != args.candidate:
                    raise RuntimeError("wrong source checkout or interactive fixture")
                report = timing_pass(view, args.candidate, reduced)
                report.update(mode=mode, candidate=args.candidate, source_commit=subprocess.check_output(
                    ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip())
                (dest / "timing.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
                visual_pass(view, dest, work, args.candidate, reduced)
            finally:
                try:
                    warnings.verify(dest, "finished")
                finally:
                    view.close()
                    view.deleteLater()
                    app.processEvents()


if __name__ == "__main__":
    main()
