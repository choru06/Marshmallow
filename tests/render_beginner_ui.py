#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Render the actual beginner guide and control center with simulated services.

Run: python3 tests/render_beginner_ui.py
Requires PySide6-Essentials, as does the Qt component test fallback.
No user's settings, installed themes, or running desktop are changed.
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
        ("Beginner-Guide.png", "guide", 440, 900),
        ("Beginner-Control-Center.png", "controls", 440, 1120),
    ]
    with tempfile.TemporaryDirectory(prefix="mm-beginner-preview-") as folder:
        imports = prepare_imports(Path(folder) / "imports")
        for filename, mode, width, height in scenes:
            view = QQuickView()
            view.engine().addImportPath(str(imports))
            view.setResizeMode(QQuickView.SizeRootObjectToView)
            view.setInitialProperties({"mode": mode, "width": width, "height": height})
            view.setSource(QUrl.fromLocalFile(str(ROOT / "tests/qml/BeginnerShowcase.qml")))
            if view.status() == QQuickView.Error:
                raise RuntimeError("Beginner UI preview could not load")
            view.resize(width, height)
            view.show()
            QTest.qWait(500)
            captured = view.grabWindow()
            if captured.isNull() or not captured.save(str(args.output_dir / filename)):
                raise RuntimeError(f"Could not render {filename}")
            print(f"Qt {qVersion()} software: {filename} ({captured.width()}x{captured.height()})")
            view.close()
            view.deleteLater()
            app.processEvents()
    return 1 if warnings else 0


if __name__ == "__main__":
    sys.exit(main())
