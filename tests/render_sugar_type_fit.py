#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Paired production ToolField/ToolChoice captures, not GPU or physical latency."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from time import monotonic_ns

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")

from PySide6.QtCore import Qt, QUrl, qVersion, qInstallMessageHandler, QtMsgType
from PySide6.QtGui import QFontDatabase, QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from sugar_evidence import render_scene

SCENE = '''
import QtQuick
import QtQuick.Layouts
import "__SHELL_URI__" as Shell

Rectangle {
    id: root
    width: 640; height: 540
    color: fixtureTheme.paper
    property bool night: false
    property bool mirror: false
    property real typeFactor: 1
    property string specimenFont: "sans"
    // Export only primitive values. PySide cannot convert generated
    // ToolField_QMLTYPE_* or ToolChoice_QMLTYPE_* pointer aliases.
    readonly property bool popupOpened: choice.popup.opened
    readonly property bool popupVisible: choice.popup.visible
    function geometryJson() {
        function findVisible(item, name) {
            if (!item || !item.visible) return null;
            if (item.objectName === name) return item;
            for (let child of item.children) {
                const found = findVisible(child, name);
                if (found) return found;
            }
            return null;
        }
        const stamp = findVisible(choice.popup.contentItem, "toolChoiceSelectionStamp");
        return JSON.stringify({
            fieldHeight: field.height,
            fieldContentHeight: field.contentHeight,
            fieldPadding: field.topPadding + field.bottomPadding,
            choiceHeight: choice.height,
            choiceTextHeight: choice.contentItem.implicitHeight,
            optionHeight: choice.optionHeight,
            popupWidth: choice.popup.width, popupHeight: choice.popup.height,
            stampWidth: stamp ? stamp.width : null,
            stampHeight: stamp ? stamp.height : null,
            currentIndex: choice.currentIndex
        });
    }
    EverydayTheme {
        id: fixtureTheme
        isDark: root.night
        fontFamily: root.specimenFont
        typeScale: ({caption: Math.round(13*root.typeFactor),
            control: Math.round(15*root.typeFactor), body: Math.round(16*root.typeFactor),
            section: Math.round(24*root.typeFactor)})
        property bool highContrast: false
        property bool reduceTransparency: false
        property string graphicsQuality: "balanced"
        property int glossStrength: 60
        property int textureStrength: 45
    }
    Text {
        x: 32; y: 22
        color: fixtureTheme.berry; font.pixelSize: 16; font.family: fixtureTheme.fontFamily
        text: "SUGAR TYPE FIT / READING STUDY"
    }
    Text {
        x: 32; y: 52
        color: fixtureTheme.ink; font.pixelSize: 23; font.family: fixtureTheme.fontFamily
        text: "글꼴과 조작 공간 · " + root.typeFactor.toFixed(1) + "× · " + (root.mirror ? "RTL" : "LTR")
    }
    ColumnLayout {
        x: 32; y: 105; width: 400
        spacing: 12
        LayoutMirroring.enabled: root.mirror
        LayoutMirroring.childrenInherit: true
        Shell.ToolField {
            id: field
            objectName: "fixtureField"
            theme: fixtureTheme
            label: "거리"
            text: "128.5"
        }
        Shell.ToolChoice {
            id: choice
            objectName: "fixtureChoice"
            theme: fixtureTheme
            label: "길이 단위"
            model: [{id:"mm",label:"밀리미터"},{id:"cm",label:"센티미터"},{id:"m",label:"미터"}]
            currentIndex: 1
        }
    }
}
'''


def capture(view, path):
    picture = view.grabWindow()
    if picture.isNull() or not picture.save(str(path)):
        raise RuntimeError("QML capture failed: " + str(path))


def descendant(root, name):
    stack = [root]
    while stack:
        obj = stack.pop()
        if obj.objectName() == name and obj.isVisible():
            return obj
        stack.extend(obj.childItems())
    return None


def opened(root):
    for _ in range(100):
        if root.property("popupOpened"):
            return
        QTest.qWait(10)
    raise RuntimeError("The real popup did not open")


def closed(root):
    for _ in range(100):
        if not root.property("popupVisible"):
            return
        QTest.qWait(10)
    raise RuntimeError("The real popup did not close")


def run(view, root, dest, scratch):
    field = descendant(root, "fixtureField")
    choice = descendant(root, "fixtureChoice")
    if field is None or choice is None:
        raise RuntimeError("Production field/choice is missing from the visual tree")
    # Three controlled settings: supported default, supported 1.3 maximum,
    # and an explicit out-of-range font stress (not a new product setting).
    cases = [("normal", 1.0, False), ("max-scale", 1.3, False),
             ("stress", 2.8, False), ("stress-rtl", 2.8, True)]
    rows, timing = [], []
    frames = scratch / "frames"
    frames.mkdir()
    count = 0

    def frame(label, number=4):
        nonlocal count
        capture(view, dest / (label + ".png"))
        for _ in range(number):
            capture(view, frames / f"{count:05d}.png")
            count += 1
            QTest.qWait(40)

    for name, scale, mirror in cases:
        root.setProperty("typeFactor", scale)
        root.setProperty("mirror", mirror)
        choice.setProperty("currentIndex", 1)
        QTest.qWait(150)
        choice.forceActiveFocus()
        frame(name + "-closed")
        QTest.keyClick(view, Qt.Key.Key_Space)
        opened(root)
        QTest.qWait(120)
        record = json.loads(root.geometryJson())
        record.update({"case": name, "scale": scale, "rtl": mirror})
        rows.append(record)
        frame(name + "-opened", 8)
        QTest.keyClick(view, Qt.Key.Key_Escape)
        closed(root)
        if choice.property("currentIndex") != 1:
            raise RuntimeError("Escape changed the committed selection")
        frame(name + "-cancel")
        # Separate dispatch/readback timings; no image capture in this pass.
        for trial in range(4):
            choice.forceActiveFocus()
            start = monotonic_ns()
            QTest.keyClick(view, Qt.Key.Key_Space)
            open_return = (monotonic_ns() - start) / 1e6
            opened(root)
            start = monotonic_ns()
            QTest.keyClick(view, Qt.Key.Key_Escape)
            close_return = (monotonic_ns() - start) / 1e6
            closed(root)
            if choice.property("currentIndex") != 1:
                raise RuntimeError("Repeated keyboard cancel changed selection")
            timing.append({"case": name, "trial": trial, "openDispatchMs": open_return,
                           "cancelDispatchMs": close_return})
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-framerate", "25",
                    "-i", str(frames / "%05d.png"), "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    str(dest / "sugar-type-fit.mp4")], check=True)
    return {"geometry": rows, "keyboardDispatch": timing, "captureNominalFps": 25,
            "limitations": "Actual production QML with fixture services. Dispatch timing excludes subsequent wait; not GPU frame time or input-to-photon. Stress 2.8 is not a supported Settings option."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    repo, output = args.repo.resolve(), args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(repo / "tests"))
    from qml_fixtures import prepare_imports
    app = QGuiApplication(sys.argv[:1])
    regular = QFontDatabase.addApplicationFont(str(repo / "typography/rounded/NanumSquareRoundR.ttf"))
    QFontDatabase.addApplicationFont(str(repo / "typography/rounded/NanumSquareRoundB.ttf"))
    families = QFontDatabase.applicationFontFamilies(regular)
    if not families:
        raise RuntimeError("Expected the real bundled font")
    for mode in ("light", "dark"):
        dest = output / mode
        dest.mkdir()
        with tempfile.TemporaryDirectory(prefix="mm-type-fit-") as folder:
            work = Path(folder)
            imports = prepare_imports(work / "imports")
            shutil.copy2(repo / "tests/qml/EverydayTheme.qml", work / "EverydayTheme.qml")
            source = work / "TypeFit.qml"
            source.write_text(render_scene(SCENE, repo / "companion-shell"), encoding="utf-8")
            warnings = []
            def message(kind, context, text):
                if kind in (QtMsgType.QtWarningMsg, QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg):
                    warnings.append(text)
            previous = qInstallMessageHandler(message)
            try:
                view = QQuickView()
                view.engine().addImportPath(str(imports))
                view.setInitialProperties({"night": mode == "dark", "specimenFont": families[0]})
                view.setSource(QUrl.fromLocalFile(str(source)))
                if view.status() != QQuickView.Status.Ready:
                    raise RuntimeError("\n".join(e.toString() for e in view.errors()))
                view.show()
                QTest.qWait(400)
                report = run(view, view.rootObject(), dest, work)
                report.update({"qt": qVersion(), "mode": mode, "fontFamily": families[0],
                    "sourceCommit": subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip(),
                    "warnings": warnings})
                (dest / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
                view.close()
                view.deleteLater()
                app.processEvents()
                if warnings:
                    raise RuntimeError(warnings)
            finally:
                qInstallMessageHandler(previous)
    return 0


if __name__ == "__main__":
    sys.exit(main())
