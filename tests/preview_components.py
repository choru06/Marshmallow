#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Render an honest before/after gallery of real Qt Quick controls, without a desktop session.

Requires PySide6. Both revisions use the same fixture, bundled Korean font and palette.
The only simulated shell services are the existing test stubs; no system actions run.

    python3 -B tests/preview_components.py --before-ref <base-commit> --output art/Improvements-Controls.png
"""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PARTS = ("TouchButton.qml", "PressSurface.qml", "PointerPull.qml", "SurfaceShadow.qml",
         "ShellGlyph.qml", "ListRow.qml", "design.js", "icons/Fluent.js", "icons/next.svg")
WIDTH, HEIGHT = 508, 340
FIXTURE = r'''
import QtQuick
import QtQuick.Layouts
import "shell" as Shell

Rectangle {
    id: root
    width: 508; height: 340
    radius: 20
    color: theme.paper
    QtObject {
        id: theme
        property color paper: swatches.view
        property color card: swatches.card
        property color tint: swatches.tint
        property color berry: swatches.accent
        property color ink: swatches.ink
        property color secondary: swatches.muted
        property color hover: Qt.tint(paper, Qt.rgba(berry.r, berry.g, berry.b, 0.08))
        property color pressed: Qt.tint(tint, Qt.rgba(berry.r, berry.g, berry.b, 0.15))
        property bool isDark: night
        property bool motionEnabled: false
        property real motionStrength: 1
        property real travel: 0
        property int radius: 16
        property string fontFamily: specimenFont
        property var typeScale: ({caption: 13, control: 15, body: 16})
        function fontAxes(weight) { return {}; }
        function duration(ms) { return 0; }
    }
    component Label: Text {
        x: 24
        color: theme.secondary
        textFormat: Text.PlainText
        font.family: theme.fontFamily
        font.pixelSize: 13
    }
    Text {
        x: 24; y: 18
        text: night ? "딸기우유 · 밤" : "딸기우유 · 낮"
        color: theme.ink
        font.family: theme.fontFamily
        font.pixelSize: 20
        font.weight: Font.Bold
    }
    Label { y: 56; text: "강조 동작 · 마우스를 올렸을 때" }
    Shell.TouchButton {
        objectName: "hoveredAction"
        x: 24; y: 79; width: 210
        theme: theme
        text: "두 창 나란히"
        strong: true
        hoverEnabled: true
    }
    Label { y: 148; text: "스위치 · 키보드로 초점을 옮겼을 때" }
    Rectangle {
        x: 20; y: 170; width: 468; height: 56
        color: theme.card
        radius: 16
        Shell.ListRow {
            objectName: "focusedRow"
            anchors.fill: parent
            theme: theme
            text: "움직임 줄이기"
            toggle: true
            current: true
            divider: false
        }
    }
    Label { y: 244; text: "컴팩트 버튼 · 실제 입력 영역" }
    RowLayout {
        x: 24; y: 269; width: 460; height: 48
        spacing: 16
        Shell.TouchButton {
            id: compact
            theme: theme
            Layout.preferredWidth: 44
            baseHeight: 44
            text: "이전"
            label: "이전 달"
        }
        Text {
            Layout.fillWidth: true
            text: Math.round(compact.width) + " × " + Math.round(compact.height) + " px"
            color: theme.secondary
            font.family: theme.fontFamily
            font.pixelSize: 15
        }
    }
}
'''


def snapshot(destination, revision=None):
    for relative in PARTS:
        target = destination / "shell" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if revision:
            result = subprocess.run(["git", "show", f"{revision}:companion-shell/{relative}"],
                                    cwd=ROOT, check=True, capture_output=True)
            target.write_bytes(result.stdout)
        else:
            shutil.copy2(ROOT / "companion-shell" / relative, target)
    (destination / "Preview.qml").write_text(FIXTURE, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before-ref", required=True, help="Git commit or ref before the improvement")
    parser.add_argument("--output", required=True, type=Path, help="PNG comparison path")
    args = parser.parse_args()
    try:
        result = subprocess.run(["git", "rev-parse", "--verify", "--end-of-options", args.before_ref + "^{commit}"],
                                cwd=ROOT, text=True, capture_output=True, check=True)
        revision = result.stdout.strip()
        if not re.fullmatch(r"[0-9a-f]{40,64}", revision):
            raise RuntimeError("A commit could not be resolved.")
    except (OSError, subprocess.SubprocessError, RuntimeError) as error:
        parser.error(f"Cannot read the before revision: {error}")

    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["QT_QUICK_BACKEND"] = "software"
    os.environ["QT_SCALE_FACTOR"] = "1"
    try:
        from PySide6.QtCore import QPoint, QRect, Qt, QUrl, qVersion
        from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QImage, QPainter
        from PySide6.QtQuick import QQuickItem, QQuickView
        from PySide6.QtTest import QTest
    except ImportError:
        parser.error("PySide6 is required: python3 -m pip install PySide6")

    app = QGuiApplication([sys.argv[0]])
    app.setQuitOnLastWindowClosed(False)
    for weight in ("R", "B"):
        font_id = QFontDatabase.addApplicationFont(str(ROOT / "typography/rounded" / f"NanumSquareRound{weight}.ttf"))
        if font_id < 0:
            raise RuntimeError("The bundled Korean font could not be loaded.")
    font_family = QFontDatabase.applicationFontFamilies(font_id)[0]
    palettes = [json.loads((ROOT / "source" / name).read_text(encoding="utf-8"))["Strawberry"]
                for name in ("palettes.json", "dark-palettes.json")]

    with tempfile.TemporaryDirectory(prefix="mm-controls-preview-") as folder:
        work = Path(folder)
        for name, source in (("before", revision), ("after", None)):
            snapshot(work / name, source)
        images = []
        for night, palette in enumerate(palettes):
            for name in ("before", "after"):
                view = QQuickView()
                view.engine().addImportPath(str(ROOT / "tests/qml/stubs"))
                view.rootContext().setContextProperty("swatches", palette)
                view.rootContext().setContextProperty("night", bool(night))
                view.rootContext().setContextProperty("specimenFont", font_family)
                view.setColor(QColor("transparent"))
                view.setSource(QUrl.fromLocalFile(str(work / name / "Preview.qml")))
                if view.status() == QQuickView.Status.Error:
                    raise RuntimeError("\n".join(error.toString() for error in view.errors()))
                view.resize(WIDTH, HEIGHT)
                view.show()
                view.requestActivate()
                app.processEvents()
                QTest.qWait(30)
                action = view.rootObject().findChild(QQuickItem, "hoveredAction")
                row = view.rootObject().findChild(QQuickItem, "focusedRow")
                QTest.mouseMove(view, QPoint(WIDTH - 4, HEIGHT - 4))
                QTest.mouseMove(view, QPoint(120, 102))
                row.forceActiveFocus(Qt.FocusReason.TabFocusReason)
                app.processEvents()
                QTest.qWait(30)
                if not action.property("hovered") or not row.property("visualFocus"):
                    raise RuntimeError(f"The {name}/{night} preview state did not settle: "
                                       f"hover={action.property('hovered')}, focus={row.property('visualFocus')}")
                image = view.grabWindow()
                if image.isNull() or (image.width(), image.height()) != (WIDTH, HEIGHT):
                    raise RuntimeError("The Qt component capture failed.")
                images.append(image)
                view.close()
                view.deleteLater()
                app.processEvents()

        canvas = QImage(1088, 886, QImage.Format.Format_ARGB32_Premultiplied)
        canvas.fill(QColor("#f3e9ec"))
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        def label(x, y, width, height, text, size, bold=False, color="#493239"):
            font = QFont(font_family)
            font.setPixelSize(size)
            font.setWeight(QFont.Weight.Bold if bold else QFont.Weight.Normal)
            painter.setFont(font)
            painter.setPen(QColor(color))
            painter.drawText(QRect(x, y, width, height), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)

        label(24, 18, 1040, 38, "작은 조작을 더 또렷하게", 28, True)
        label(24, 58, 1040, 26, "강조색은 선명하게 · 초점은 또렷하게 · 터치 영역은 48px 이상", 15)
        label(24, 94, 508, 28, "변경 전", 20, True)
        label(556, 94, 508, 28, "변경 후", 20, True)
        for image, (x, y) in zip(images, ((24, 130), (556, 130), (24, 490), (556, 490))):
            painter.drawImage(x, y, image)
        label(24, 844, 1040, 26,
              f"Qt {qVersion()} · 같은 입력 상태와 저장소의 한글 글꼴로 렌더링한 부품 비교입니다. Plasma 세션 캡처는 아닙니다.",
              13, color="#7b5d66")
        painter.end()
        canvas.setText("Description", f"Real Qt Quick controls; before {revision}; after working tree; no Plasma session.")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        if not canvas.save(str(args.output), "PNG"):
            raise RuntimeError("The comparison PNG could not be saved.")
    print(f"Saved {args.output}: 1088×886, Qt {qVersion()}, before {revision[:12]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
