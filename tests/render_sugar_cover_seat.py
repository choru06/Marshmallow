#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Paired production-QML cover-readiness evidence; synthetic local MPRIS service."""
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
from PySide6.QtCore import QPointF, QUrl, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickItem, QQuickView
from PySide6.QtTest import QTest
from sugar_evidence import EvidenceWarnings, render_scene
from render_sugar_skin import capture

SCENE = '''
import QtQuick
import Quickshell.Services.Mpris
import "__SHELL_URI__" as Shell

Rectangle {
    id: root
    width: 640; height: 360
    property bool night: false
    property string coverUri: ""
    property alias compactHeight: island.compactHeight
    readonly property bool expanded: island.expanded
    readonly property real inputWidth: island.inputWidth
    color: fixtureTheme.paper
    function installCover() { player.trackArtUrl = coverUri; }
    function clearCover() { player.trackArtUrl = ""; }
    function restrictCover(value) { fixtureTheme.mediaArtworkMode = value ? "off" : "local"; }
    function collapseIsland() { island.collapse(); }
    Shell.Config {
        id: fixtureTheme
        Component.onCompleted: applyOptions(normalized({
            appearanceMode: root.night ? "dark" : "light",
            material: "milk", animationsEnabled: true, reducedMotion: false,
            motionStrength: 1, motionDistance: 12, mediaArtworkMode: "local",
            islandAutoCollapseSeconds: 0
        }))
    }
    QtObject {
        id: player
        property string dbusName: "org.mpris.MediaPlayer2.coverfixture"
        property string identity: "테스트 재생기"
        property string trackTitle: "작은 하루 — 늦게 도착하는 앨범 표지"
        property string trackArtist: "마시멜로"
        property string trackAlbum: "작은 하루"
        property string trackArtUrl: ""
        property int uniqueId: 1
        property int playbackState: MprisPlaybackState.Playing
        readonly property bool isPlaying: playbackState === MprisPlaybackState.Playing
        property bool canTogglePlaying: true
        property bool canGoNext: false
        property bool canGoPrevious: false
        property bool canSeek: false
        property bool canRaise: false
        property bool positionSupported: false
        property bool lengthSupported: false
        property real length: 0
        property real position: 0
        function togglePlaying() { playbackState = isPlaying ? MprisPlaybackState.Paused : MprisPlaybackState.Playing; }
    }
    QtObject {
        id: countdown
        property bool running: false
        property bool paused: false
        property bool finished: false
        property bool focus: false
        property bool rest: false
        property bool lastWasFocus: false
        property bool lastWasRest: false
        property bool canRepeat: false
        property bool canResetPaused: false
        property bool canSubtractMinute: false
        property int total: 300
        property int remaining: 300
        property real progress: 0
    }
    Shell.MediaState { id: fixtureMedia }
    Text { x: 32; y: 28; color: fixtureTheme.ink; text: "MEDIA / COVER READINESS"; font.pixelSize: 16 }
    Shell.Island {
        id: island
        x: 32; y: 96
        availableWidth: 480; availableHeight: 250
        theme: fixtureTheme
        timer: countdown
        media: fixtureMedia
        spectrumCommand: ["fixture-spectrum", "--audio-spectrum"]
    }
    Component.onCompleted: Mpris.players.values = [player]
}
'''


def wait_state(item, name, expected, timeout=3000):
    deadline = time.monotonic() + timeout/1000
    while item.property(name) != expected and time.monotonic() < deadline:
        QTest.qWait(10)
    if item.property(name) != expected:
        raise RuntimeError(f"{name} did not become {expected!r}")


def collect(view, output, work):
    root = view.rootObject()
    artwork = root.findChild(QQuickItem, "islandCompactArtwork")
    label = root.findChild(QQuickItem, "islandCompactLabel")
    glyph = root.findChild(QQuickItem, "islandCompactGlyph")
    button = root.findChild(QQuickItem, "islandExpand")
    if not all((artwork, label, glyph, button)):
        raise RuntimeError("production media layout not found")
    frames = work / "cover-frames"
    frames.mkdir()
    results, timing, index = [], [], 0
    def pose():
        point = label.mapToScene(QPointF(0, 0))
        return {"label_x": point.x(), "label_y": point.y(), "label_width": label.width(),
                "input_width": root.property("inputWidth"), "ready": artwork.property("showingArtwork"),
                "glyph_visible": glyph.isVisible()}
    for height in (48, 32):
        root.setProperty("compactHeight", height)
        root.clearCover()
        root.restrictCover(False)
        wait_state(artwork, "showingArtwork", False)
        QTest.qWait(450)
        before = pose()
        capture(view, output / f"{height}-empty.png")
        # Capture no images during timing; source-to-Ready includes the synthetic
        # local decode and event delivery, not GPU frame time or real network latency.
        started = time.monotonic_ns()
        root.installCover()
        wait_state(artwork, "showingArtwork", True)
        timing.append({"height": height, "local_source_to_ready_ms": (time.monotonic_ns()-started)/1e6})
        QTest.qWait(450)
        ready = pose()
        capture(view, output / f"{height}-ready.png")
        root.restrictCover(True)
        wait_state(artwork, "showingArtwork", False)
        QTest.qWait(450)
        restricted = pose()
        capture(view, output / f"{height}-restricted.png")
        results.append({"height": height, "empty": before, "ready": ready, "restricted": restricted,
                        "ready_label_shift": ready["label_x"]-before["label_x"],
                        "ready_width_delta": ready["label_width"]-before["label_width"]})
        # Record the real paint separately from timing.
        for enabled in (False, True, False):
            root.restrictCover(enabled)
            for _ in range(12):
                QTest.qWait(40)
                capture(view, frames / f"{index:05d}.png")
                index += 1
        if not button.isVisible() or not button.isEnabled():
            raise RuntimeError("folded media button not interactive")
        start = time.monotonic_ns()
        p = button.mapToScene(QPointF(button.width()/2, button.height()/2)).toPoint()
        QTest.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p, 0)
        if not root.property("expanded"):
            raise RuntimeError("media island click did not open")
        timing[-1]["synthetic_click_and_state_readback_ms"] = (time.monotonic_ns()-start)/1e6
        root.collapseIsland()
        QTest.qWait(450)
    (output / "cover-geometry.json").write_text(json.dumps({"states": results, "timing": timing,
        "limitations": "Local synthetic MPRIS and offscreen software QML; capture frames are not performance measurements."},
        indent=2) + "\n", encoding="utf-8")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-framerate", "25", "-i", str(frames / "%05d.png"), "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", str(output / "cover-readiness.mp4")], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    repo = args.repo.resolve()
    sys.path.insert(0, str(repo / "tests"))
    from qml_fixtures import prepare_imports
    app = QGuiApplication(sys.argv[:1])
    for mode in ("light", "dark"):
        dest = args.output_dir.resolve() / mode
        dest.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="mm-cover-seat-") as directory:
            work = Path(directory)
            imports = prepare_imports(work / "imports")
            source = work / "CoverStudy.qml"
            source.write_text(render_scene(SCENE, repo / "companion-shell"), encoding="utf-8")
            view = QQuickView()
            warnings = EvidenceWarnings()
            view.engine().warnings.connect(warnings.collect)
            view.engine().addImportPath(str(imports))
            view.setInitialProperties({"night": mode == "dark", "coverUri": (repo / "companion-shell/icons/play.svg").as_uri()})
            view.setSource(QUrl.fromLocalFile(str(source)))
            if view.status() != QQuickView.Status.Ready:
                raise RuntimeError("\n".join(e.toString() for e in view.errors()))
            view.show()
            QTest.qWait(700)
            warnings.verify(dest, "ready")
            try:
                collect(view, dest, work)
                (dest / "source-commit.txt").write_text(subprocess.check_output(
                    ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True), encoding="utf-8")
            finally:
                warnings.verify(dest, "captured")
            view.close()
            view.deleteLater()
            app.processEvents()
    return 0


if __name__ == "__main__":
    sys.exit(main())
