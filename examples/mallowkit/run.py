# SPDX-License-Identifier: MIT
"""Run a source-tree MallowKit example without app registration or a desktop session."""
import argparse
from contextlib import contextmanager
from pathlib import Path
import sys

from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from apps.native.host import AppHost, dispose_native_host

SCREENS = {"list-detail": "ListDetail.qml", "settings-form": "SettingsForm.qml"}


@contextmanager
def example(name, *, dark=False, high_contrast=False, reduced_motion=False, warnings=None):
    source = HERE / SCREENS[name]
    host = AppHost(dark=dark, reduced_motion=reduced_motion, appearance_settings={
        "highContrast": high_contrast, "graphicsOnBattery": False,
    })
    engine = QQmlApplicationEngine()
    try:
        engine.addImportPath(str(ROOT / "apps/native/qml"))
        engine.setInitialProperties({"host": host})
        if warnings is not None:
            engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
        engine.load(QUrl.fromLocalFile(str(source)))
        if not engine.rootObjects():
            raise RuntimeError(f"Cannot load {source.name}")
        yield engine.rootObjects()[0], host
    finally:
        dispose_native_host(host, engine)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("screen", choices=SCREENS)
    parser.add_argument("--dark", action="store_true")
    parser.add_argument("--high-contrast", action="store_true")
    parser.add_argument("--reduced-motion", action="store_true")
    args = parser.parse_args()
    QQuickStyle.setStyle("Basic")
    app = QGuiApplication(sys.argv[:1])
    with example(args.screen, dark=args.dark, high_contrast=args.high_contrast,
                 reduced_motion=args.reduced_motion):
        return app.exec()


if __name__ == "__main__":
    sys.exit(main())
