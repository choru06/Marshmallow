#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Render the actual theme components, with stand-in services and sample content.

Run from the repository root: python3 tests/render_themes.py
Needs the same PySide6-Essentials runtime as shell_components.py; no desktop.
"""
from pathlib import Path
import argparse
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")
from PySide6.QtCore import QUrl, QtMsgType, qInstallMessageHandler, qVersion
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from qml_fixtures import ROOT, prepare_imports


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "art")
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    warnings = []

    def message(kind, context, text):
        if kind in (QtMsgType.QtWarningMsg, QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg):
            warnings.append(text)
            print(text, file=sys.stderr)

    qInstallMessageHandler(message)
    app = QGuiApplication(sys.argv[:1])
    scenes = [
        ("Material-Themes-Light.png", 1080, 2250, False, "gallery"),
        ("Material-Themes-Dark.png", 1080, 2250, True, "gallery"),
        ("Theme-Mixer.png", 940, 1500, False, "mix"),
        ("Theme-Mixer-Narrow.png", 390, 900, False, "mix"),
        ("Customization-Accent.png", 940, 1500, False, "colors"),
        ("Theme-Effects-Light.png", 1080, 1020, False, "effects"),
        ("Theme-Effects-Dark.png", 1080, 1020, True, "effects"),
    ]
    with tempfile.TemporaryDirectory(prefix="mm-theme-preview-") as folder:
        imports = prepare_imports(Path(folder) / "imports")
        for filename, width, height, night, mode in scenes:
            view = QQuickView()
            view.engine().addImportPath(str(imports))
            view.setResizeMode(QQuickView.SizeRootObjectToView)
            view.setInitialProperties({"night": night, "mode": mode, "width": width, "height": height})
            scene = "ThemeEffectsShowcase.qml" if mode == "effects" else "ThemeShowcase.qml"
            view.setSource(QUrl.fromLocalFile(str(ROOT / "tests/qml" / scene)))
            if view.status() == QQuickView.Error:
                raise RuntimeError("Theme preview could not load")
            view.resize(width, height)
            view.show()
            QTest.qWait(500)
            output = args.output_dir / filename
            captured = view.grabWindow()
            if captured.isNull() or not captured.save(str(output)):
                raise RuntimeError(f"Could not render {filename}")
            print(f"Qt {qVersion()} software: {filename} ({captured.width()}x{captured.height()})")
            view.close()
            view.deleteLater()
            app.processEvents()
    return 1 if warnings else 0


if __name__ == "__main__":
    sys.exit(main())
