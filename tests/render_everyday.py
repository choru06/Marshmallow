#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Render the actual everyday QML controls, using sample state and no desktop.

These previews do not claim physical touch, Wayland or Spectacle verification.
"""
import argparse
import os
from pathlib import Path
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")
from PySide6.QtCore import QObject, QMetaObject, QUrl, Qt, Q_ARG, QtMsgType, qInstallMessageHandler, qVersion
from PySide6.QtGui import QFontDatabase, QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from everyday_fixtures import ROOT, prepare


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "art")
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    app = QGuiApplication(sys.argv[:1])
    regular = QFontDatabase.addApplicationFont(str(ROOT / "typography/rounded/NanumSquareRoundR.ttf"))
    QFontDatabase.addApplicationFont(str(ROOT / "typography/rounded/NanumSquareRoundB.ttf"))
    families = QFontDatabase.applicationFontFamilies(regular)
    font = families[0] if families else "sans"
    warnings = []

    def message(kind, context, text):
        if kind in (QtMsgType.QtWarningMsg, QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg):
            warnings.append(text)
            print(text, file=sys.stderr)

    previous = qInstallMessageHandler(message)
    try:
        with tempfile.TemporaryDirectory(prefix="mm-everyday-preview-") as directory:
            work = Path(directory)
            imports = prepare(work)
            scenes = [
                ("Everyday-Units.png", "units", 440, 850, False),
                ("Everyday-Ratio.png", "ratio", 440, 1180, False),
                ("Everyday-Color.png", "color", 440, 1160, True),
                ("Everyday-Color-HSL.png", "color", 440, 1340, False),
                ("Everyday-Date.png", "date", 440, 1000, False),
                ("Everyday-Weekdays.png", "date", 440, 1120, False),
                ("Everyday-Capture.png", "capture", 420, 600, False),
                ("Everyday-Narrow.png", "units", 300, 380, True),
            ]
            for name, section, width, height, night in scenes:
                view = QQuickView()
                view.engine().addImportPath(str(imports))
                view.setResizeMode(QQuickView.SizeRootObjectToView)
                view.setInitialProperties({"section": section, "night": night, "previewFont": font})
                view.setSource(QUrl.fromLocalFile(str(work / "EverydayShowcase.qml")))
                if view.status() == QQuickView.Error:
                    raise RuntimeError("Preview could not load")
                view.resize(width, height)
                view.show()
                QTest.qWait(150)
                if name == "Everyday-Color-HSL.png":
                    root = view.rootObject()
                    root.findChild(QObject, "colorForeground").setProperty("text", "#6C3B91")
                    root.findChild(QObject, "colorOpacity").setProperty("text", "72")
                    mode = root.findChild(QObject, "colorMode")
                    mode.setProperty("currentIndex", 2)
                    if not QMetaObject.invokeMethod(mode, "activated", Qt.DirectConnection, Q_ARG(int, 2)):
                        raise RuntimeError("Could not select HSL input")
                    QTest.qWait(100)
                elif name == "Everyday-Weekdays.png":
                    root = view.rootObject()
                    root.findChild(QObject, "dateStart").setProperty("text", "2026-12-04")
                    root.findChild(QObject, "dateEnd").setProperty("text", "2026-12-07")
                    root.findChild(QObject, "dateOffset").setProperty("text", "1")
                    root.findChild(QObject, "dateCountingMode").setProperty("currentIndex", 1)
                    QTest.qWait(100)
                image = view.grabWindow()
                if image.isNull() or not image.save(str(args.output_dir / name)):
                    raise RuntimeError(f"Could not save {name}")
                print(f"Qt {qVersion()}, offscreen/software: {name} ({width}×{height})")
                view.close()
                view.deleteLater()
                app.processEvents()
    finally:
        qInstallMessageHandler(previous)
    return int(bool(warnings))


if __name__ == "__main__":
    sys.exit(main())
