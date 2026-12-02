#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Render real appearance components with fixture settings, without a desktop session."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QUICK_BACKEND"] = "software"

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QFontDatabase, QGuiApplication
from PySide6.QtQuick import QQuickView

ROOT = Path(__file__).resolve().parents[1]
SCENE = '''import QtQuick
import QtQuick.Controls
import "."
import "shell" as Shell
Rectangle {
    id: root
    width: WIDTH
    height: HEIGHT
    color: theme.paper
    TestTheme { id: theme; flavour: FLAVOUR; appearanceMode: MODE; animationsEnabled: true }
    Flickable {
        anchors.fill: parent
        anchors.margins: 24
        contentWidth: width
        contentHeight: content.height
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        ScrollIndicator.vertical: ScrollIndicator {}
        Column {
            id: content
            width: parent.width
            spacing: 20
            Text {
                text: "모양과 움직임"
                color: theme.ink
                font.family: theme.fontFamily
                font.weight: Font.Bold
                font.pixelSize: 28
            }
            Shell.AppearanceSettings { width: parent.width; height: implicitHeight; theme: theme }
        }
    }
}'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--flavour", choices=("Strawberry", "Cream", "Lavender", "Mint"), default="Strawberry")
    parser.add_argument("--dark", action="store_true")
    parser.add_argument("--width", type=int, default=808)
    parser.add_argument("--height", type=int, default=1000)
    args = parser.parse_args()
    if not (320 <= args.width <= 2000 and 320 <= args.height <= 2400):
        parser.error("preview dimensions must fit 320–2000 × 320–2400 pixels")
    app = QGuiApplication([])
    for name in ("NanumSquareRoundR.ttf", "NanumSquareRoundB.ttf"):
        if QFontDatabase.addApplicationFont(str(ROOT / "typography/rounded" / name)) < 0:
            raise RuntimeError(f"Could not load bundled font: {name}")
    with tempfile.TemporaryDirectory(prefix="mm-appearance-") as folder:
        work = Path(folder)
        shutil.copytree(ROOT / "companion-shell", work / "shell",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        shutil.copy2(ROOT / "tests/qml/TestTheme.qml", work / "TestTheme.qml")
        palettes = ".pragma library\n"
        for name, filename in (("light", "palettes.json"), ("dark", "dark-palettes.json")):
            data = json.loads((ROOT / "source" / filename).read_text(encoding="utf-8"))
            palettes += f"var {name} = {json.dumps(data, ensure_ascii=False)};\n"
        (work / "TestPalettes.js").write_text(palettes, encoding="utf-8")
        scene = SCENE.replace("WIDTH", str(args.width)).replace("HEIGHT", str(args.height))
        scene = scene.replace("FLAVOUR", json.dumps(args.flavour)).replace("MODE", json.dumps("dark" if args.dark else "light"))
        (work / "preview.qml").write_text(scene, encoding="utf-8")
        view = QQuickView()
        view.engine().addImportPath(str(ROOT / "tests/qml/stubs"))
        warnings = []
        view.engine().warnings.connect(lambda errors: warnings.extend(error.toString() for error in errors))
        view.setSource(QUrl.fromLocalFile(str(work / "preview.qml")))
        if view.status() == QQuickView.Status.Error:
            raise RuntimeError("\n".join(error.toString() for error in view.errors()))
        view.show()
        result = {"ok": False}

        def capture():
            image = view.grabWindow()
            args.output.parent.mkdir(parents=True, exist_ok=True)
            result["ok"] = not image.isNull() and image.save(str(args.output)) and not warnings
            app.quit()

        QTimer.singleShot(350, capture)
        app.exec()
        view.close()
        if not result["ok"]:
            raise RuntimeError("Could not render appearance preview\n" + "\n".join(warnings))
    print(args.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
