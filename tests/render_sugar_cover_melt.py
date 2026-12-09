#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compare actual MediaArtwork arrival, not physical GPU or input latency."""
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
from sugar_evidence import EvidenceWarnings, render_scene
from render_sugar_skin import capture, distribution

SCENE = '''
import QtQuick
import "__SHELL_URI__" as Shell
Rectangle {
    id: root
    width: 600; height: 300
    property bool night: false
    property string coverUrl: ""
    readonly property bool ready: artwork.showingArtwork
    color: fixtureTheme.paper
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
        x: 36; y: 24
        text: "SUGAR COVER MELT / ARRIVAL STUDY"
        color: fixtureTheme.berry; font.pixelSize: 15
    }
    Rectangle {
        x: 36; y: 70; width: 528; height: 140
        radius: 24; color: fixtureTheme.card
        Shell.MediaArtwork {
            id: artwork
            x: 24; y: 38; width: 64; height: 64
            theme: fixtureTheme
            artworkUrl: root.coverUrl
            title: "작은 하루"
        }
        Text {
            x: 108; y: 47
            text: "작은 하루"
            color: fixtureTheme.ink
            font.family: fixtureTheme.fontFamily; font.pixelSize: 24
        }
        Text {
            x: 108; y: 83
            text: "마시멜로 · 표지 준비"
            color: fixtureTheme.secondary
            font.family: fixtureTheme.fontFamily; font.pixelSize: 15
        }
    }
}
'''

# Deterministic opaque fixture art, not a remote fetch or a generated album.
COVER = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128" width="128" height="128">
<rect width="128" height="128" fill="#f4c4ce"/>
<circle cx="92" cy="32" r="16" fill="#fff5cd"/>
<path d="M0 83 Q28 46 64 83 T128 83 V128 H0Z" fill="#9d7193"/>
<path d="M0 105 Q36 70 70 104 T128 99 V128 H0Z" fill="#704f73"/>
</svg>"""


def item(root, name):
    stack = [root]
    while stack:
        node = stack.pop()
        if node.objectName() == name:
            return node
        stack.extend(node.childItems())
    raise RuntimeError("Missing production item: " + name)


def wait_ready(root, expected):
    limit = time.monotonic() + 3
    while root.property("ready") != expected:
        if time.monotonic() >= limit:
            raise RuntimeError("MediaArtwork readiness timeout")
        QTest.qWait(5)


def reset(root):
    root.setProperty("coverUrl", "")
    wait_ready(root, False)
    QTest.qWait(350)


def sample(root, origin):
    image = item(root, "mediaArtworkImage")
    placeholder = item(root, "mediaArtworkPlaceholder")
    center = image.mapToItem(image.parentItem(), QPointF(image.width() / 2, image.height() / 2))
    return {"elapsed_ms": round((time.monotonic_ns() - origin) / 1e6, 3),
            "painted_shift_y": center.y() - image.parentItem().height() / 2,
            "ready": root.property("ready"),
            "image_opacity": image.opacity() if image.isVisible() else 0,
            "placeholder_opacity": placeholder.opacity() if placeholder.isVisible() else 0}


def visual_pass(view, output, work, cover_url):
    root = view.rootObject()
    reset(root)
    capture(view, output / "missing.png")
    frames = work / "frames"
    frames.mkdir()
    origin = time.monotonic_ns()
    samples = []
    root.setProperty("coverUrl", cover_url)
    for index in range(18):
        capture(view, frames / f"{index:05d}.png")
        samples.append(sample(root, origin))
        QTest.qWait(25)
    wait_ready(root, True)
    QTest.qWait(450)
    capture(view, output / "settled.png")
    if sample(root, origin)["image_opacity"] != 1 or sample(root, origin)["placeholder_opacity"] != 0:
        raise RuntimeError("Artwork did not settle")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-framerate", "40", "-i", str(frames / "%05d.png"),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    str(output / "arrival.mp4")], check=True)
    (output / "opacity-samples.json").write_text(json.dumps({
        "samples": samples, "video_fps": 40,
        "limitations": "Actual QML grabs and effective layer opacities; capture overhead excluded from timing pass."
    }, indent=2) + "\n", encoding="utf-8")


def timing_pass(view, cover_url):
    root = view.rootObject()
    swaps, intervals, ready_ms, trials = [], [], [], []
    callback = lambda: swaps.append(time.monotonic_ns())
    view.frameSwapped.connect(callback, Qt.ConnectionType.DirectConnection)
    try:
        for _ in range(8):
            reset(root)
            swaps.clear()
            start = time.monotonic_ns()
            root.setProperty("coverUrl", cover_url)
            wait_ready(root, True)
            ready_ms.append((time.monotonic_ns() - start) / 1e6)
            QTest.qWait(450)
            times = list(swaps)
            delta = [(b-a)/1e6 for a,b in zip(times,times[1:]) if b>a]
            intervals.extend(delta)
            trials.append({"frame_swaps": len(times), "intervals_ms": delta})
    finally:
        view.frameSwapped.disconnect(callback)
    return {"qt": qVersion(), "platform": os.environ.get("QT_QPA_PLATFORM"),
            "backend_requested": os.environ.get("QT_QUICK_BACKEND"),
            "source_assignment_to_ready_readback": distribution(ready_ms),
            "frame_swapped_intervals": distribution(intervals),
            "frame_samples_complete": all(t["frame_swaps"] >= 2 for t in trials),
            "trials": trials,
            "limitations": "Offscreen local fixture (including warm cache and 5ms polling), not disk/network benchmark, user input-to-photon or GPU render time."}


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
        with tempfile.TemporaryDirectory(prefix="mm-cover-melt-") as directory:
            work = Path(directory)
            imports = prepare_imports(work / "imports")
            cover = work / "fixture.svg"
            cover.write_text(COVER, encoding="utf-8")
            source = work / "CoverMelt.qml"
            source.write_text(render_scene(SCENE, repo / "companion-shell"), encoding="utf-8")
            view = QQuickView()
            warnings = EvidenceWarnings()
            view.engine().warnings.connect(warnings.collect)
            view.engine().addImportPath(str(imports))
            view.setInitialProperties({"night": mode == "dark"})
            view.setSource(QUrl.fromLocalFile(str(source)))
            if view.status() != QQuickView.Status.Ready:
                raise RuntimeError("\n".join(e.toString() for e in view.errors()))
            view.show()
            QTest.qWait(700)
            warnings.verify(dest, "ready")
            try:
                report = timing_pass(view, cover.as_uri())
                report["source_commit"] = subprocess.check_output(
                    ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
                report["appearance"] = mode
                (dest / "timing.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
                visual_pass(view, dest, work, cover.as_uri())
            finally:
                warnings.verify(dest, "captured")
                view.close()
                view.deleteLater()
                app.processEvents()
    return 0


if __name__ == "__main__":
    sys.exit(main())
