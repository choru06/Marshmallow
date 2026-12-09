#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Paired production dock marker rendering; synthetic model, not input-to-photon."""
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
from PySide6.QtCore import QPoint, QPointF, QUrl, Qt, qVersion
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickItem, QQuickView
from PySide6.QtTest import QTest
from sugar_evidence import EvidenceWarnings, render_scene
from render_sugar_skin import capture, distribution

SCENE = '''
import QtQuick
import "__SHELL_URI__" as Shell

Rectangle {
    id: root
    width: 800; height: 600
    property bool night: false
    property var paletteData: ({})
    property var icons: []
    property int count: 1
    readonly property int activationCount: tasks.activated.length
    color: testTheme.paper

    __DOCK_FIXTURE_OBJECTS__

    Shell.DockFixture {
        id: dockScene
        anchors.fill: parent
        theme: testTheme
        targetScreen: output
    }
    Text {
        x: 32; y: 24
        text: "SUGAR BEADS / WINDOW MARKERS"
        color: testTheme.berry; font.pixelSize: 16
    }
    Text {
        x: 32; y: 56
        text: root.count === 1 ? "창 1개" : "창 2개"
        color: testTheme.ink; font.pixelSize: 26
    }
    function reduceMotion() { testTheme.reducedMotion = true; }
    function setCount(value) {
        root.count = value;
        tasks.appCounts = ({"test.app1": value});
    }
    Component.onCompleted: {
        testTheme.isDark = root.night;
        testTheme.paper = root.paletteData.view;
        testTheme.card = root.paletteData.card;
        testTheme.tint = root.paletteData.tint;
        testTheme.berry = root.paletteData.accent;
        testTheme.ink = root.paletteData.ink;
        testTheme.secondary = root.paletteData.muted;
        testTheme.pressed = Qt.tint(testTheme.card, Qt.rgba(testTheme.berry.r, testTheme.berry.g, testTheme.berry.b, .18));
        testTheme.hover = Qt.tint(testTheme.card, Qt.rgba(testTheme.berry.r, testTheme.berry.g, testTheme.berry.b, .08));
        testTheme.dockAutoHide = false;
        testTheme.durationLimit = 700;
        dockScene.taskMonitor = tasks;
        root.setCount(1);
        dockScene.pinnedEntries = [
            {entry:{id:"test.app0",name:"파일",iconUri:root.icons[0]},pinned:true,running:""},
            {entry:{id:"test.app1",name:"메모",iconUri:root.icons[1]},pinned:true,running:"test.app1"},
            {entry:{id:"test.app2",name:"설정",iconUri:root.icons[2]},pinned:true,running:""}
        ];
        dockScene.revealDock(false, true);
    }
}
'''


def target(view, name):
    item = view.rootObject().findChild(QQuickItem, name)
    if item is None:
        raise RuntimeError("missing production dock item: " + name)
    return item


def set_count(view, count):
    view.rootObject().setCount(count)
    if target(view, "pinned-test.app1").property("windowCount") != count:
        raise RuntimeError("window-count model did not reach the actual dock delegate")


def geometry(view):
    primary = target(view, "runningIndicator-test.app1")
    bead = target(view, "secondWindowDot-test.app1")
    button = target(view, "pinned-test.app1")
    return {"primary_x":primary.x(), "primary_width":primary.width(),
            "bead_x":bead.x(), "bead_width":bead.width(), "bead_opacity":bead.opacity(),
            "gap":bead.x()-primary.x()-primary.width(),
            "group_center_error":(primary.x()+bead.x()+bead.width()-primary.parentItem().width())/2,
            "hit_width":button.width(), "hit_height":button.height()}


def click(view):
    button = target(view, "pinned-test.app1")
    if not button.isVisible() or not button.isEnabled():
        raise RuntimeError("running-app control is unavailable")
    point = button.mapToScene(QPointF(button.width()/2, button.height()/2)).toPoint()
    root = view.rootObject()
    before = root.property("activationCount")
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point, 0)
    if root.property("activationCount") != before + 1:
        raise RuntimeError("actual dock click did not activate exactly one running app")


def timing_pass(view):
    swaps, intervals, inputs, trials = [], [], [], []
    def callback():
        swaps.append(time.monotonic_ns())
    view.frameSwapped.connect(callback, Qt.ConnectionType.DirectConnection)
    try:
        for _ in range(6):
            for count in (2, 1):
                QTest.qWait(500)
                swaps.clear()
                set_count(view, count)
                QTest.qWait(650)
                sample = list(swaps)
                delta = [(b-a)/1e6 for a,b in zip(sample,sample[1:]) if b>a]
                intervals.extend(delta)
                trials.append({"count":count,"frame_swaps":len(sample),"intervals_ms":delta})
            start = time.monotonic_ns()
            click(view)
            inputs.append((time.monotonic_ns()-start)/1e6)
            QTest.mouseMove(view, QPoint(20, 20), 0)
            QTest.qWait(400)
    finally:
        view.frameSwapped.disconnect(callback)
    return {"qt":qVersion(), "platform":os.environ.get("QT_QPA_PLATFORM"),
            "backend_requested":os.environ.get("QT_QUICK_BACKEND"),
            "input_dispatch_and_activation_readback":distribution(inputs),
            "window_count_frame_swapped_intervals":distribution(intervals),
            "frame_samples_complete":all(t["frame_swaps"] >= 2 for t in trials),
            "trials":trials,
            "limitations":"Software offscreen production dock fixture with synthetic window counts and a task service stand-in. Frame callbacks and QTest dispatch/readback are not GPU timing or physical input-to-photon. No image grabs in timing pass."}


def visual_pass(view, output, work):
    root = view.rootObject()
    set_count(view, 1)
    QTest.qWait(650)
    capture(view, output / "single.png")
    frames = work / "frames"
    frames.mkdir()
    samples = []
    origin = time.monotonic_ns()
    def frame():
        sample = geometry(view)
        sample["capture_elapsed_ms"] = round((time.monotonic_ns()-origin)/1e6,3)
        capture(view, frames / f"{len(samples):05d}.png")
        samples.append(sample)
    frame()
    set_count(view, 2)
    for _ in range(20):
        QTest.qWait(33)
        frame()
    capture(view, output / "multiple.png")
    set_count(view, 1)
    for _ in range(20):
        QTest.qWait(33)
        frame()
    capture(view, output / "merged.png")
    # Capture a rapid reversal as a separate continuous sequence.
    set_count(view, 2)
    for _ in range(3):
        QTest.qWait(33)
        frame()
    set_count(view, 1)
    for _ in range(20):
        QTest.qWait(33)
        frame()
    subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-y",
                    "-framerate","30","-i",str(frames/"%05d.png"),
                    "-c:v","libx264","-pix_fmt","yuv420p",
                    str(output/"bead-morph.mp4")],check=True)
    (output/"capture-times.json").write_text(json.dumps({
        "samples":samples,"video_fps":30,
        "note":"Actual QML grab samples and delegate geometry, fixed playback; not render timing."
    },indent=2)+"\n",encoding="utf-8")
    root.reduceMotion()
    set_count(view, 2)
    QTest.qWait(80)
    capture(view, output / "reduced-motion.png")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    repo, output = args.repo.resolve(), args.output_dir.resolve()
    sys.path.insert(0, str(repo / "tests"))
    from shell_components import prepare_component
    from dock_fixture import qml_block
    test_source = (repo / "tests/qml/tst_dock.qml").read_text(encoding="utf-8")
    objects = []
    for object_id in ("testTheme", "output", "tasks"):
        start = test_source.index("    QtObject {\n        id: " + object_id)
        objects.append(qml_block(test_source, start)[0])
    template = SCENE.replace("__DOCK_FIXTURE_OBJECTS__", "\n".join(objects))
    app = QGuiApplication(sys.argv[:1])
    for mode in ("light", "dark"):
        dest = output / mode
        dest.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="mm-sugar-beads-") as directory:
            work = Path(directory)
            _, imports = prepare_component(repo / "tests/qml/tst_dock.qml", work)
            # Stub external icon discovery only; show the repository's real static artwork.
            stub = work / "shell/app-icons/AppIcons.qml"
            original = stub.read_text(encoding="utf-8")
            old_source = 'function source(entry, fallback, generic) { return ""; }'
            if original.count(old_source) != 1:
                raise RuntimeError("dock icon fixture changed")
            stub.write_text(original.replace(old_source,
                'function source(entry, fallback, generic) { return entry && entry.iconUri ? entry.iconUri : ""; }'),
                encoding="utf-8")
            icon_dir = repo / "data/icons/MarshmallowPaper/scalable/apps"
            icons = [(icon_dir / name).as_uri() for name in
                     ("system-file-manager.svg","accessories-text-editor.svg","preferences-system.svg")]
            palette_file = "dark-palettes.json" if mode == "dark" else "palettes.json"
            palette = json.loads((repo / "source" / palette_file).read_text(encoding="utf-8"))["Strawberry"]
            source = work / "BeadsStudy.qml"
            source.write_text(render_scene(template, work / "shell"), encoding="utf-8")
            view = QQuickView()
            warnings = EvidenceWarnings()
            view.engine().warnings.connect(warnings.collect)
            view.engine().addImportPath(str(imports))
            view.setInitialProperties({"night":mode == "dark","paletteData":palette,"icons":icons})
            try:
                view.setSource(QUrl.fromLocalFile(str(source)))
                if view.status() != QQuickView.Status.Ready:
                    raise RuntimeError("\n".join(e.toString() for e in view.errors()))
                view.show()
                QTest.qWait(700)
                warnings.verify(dest, "ready")
                report = timing_pass(view)
                report["source_commit"] = subprocess.check_output(
                    ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
                report["appearance"] = mode
                (dest / "timing.json").write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
                visual_pass(view, dest, work)
            finally:
                warnings.verify(dest, "captured")
                view.close()
                view.deleteLater()
                app.processEvents()
    return 0


if __name__ == "__main__":
    sys.exit(main())
