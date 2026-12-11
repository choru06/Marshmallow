# SPDX-License-Identifier: MIT
"""Load the real status chip in Qt Quick under the existing Shell test stubs."""
from pathlib import Path

from dock_fixture import qml_block


def prepare_battery_chip_fixture(source_path: Path, destination: Path) -> None:
    source = source_path.read_text(encoding="utf-8")
    start = source.index("        MaterialSurface {\n            id: statusBody\n")
    body, end = qml_block(source, start)
    start = source.index("        QQC.AbstractButton {\n            id: status\n", end)
    button, _ = qml_block(source, start)
    for name in ("batterySegment", "bellSegment"):
        body = body.replace(f"id: {name}\n", f'id: {name}\n                    objectName: "{name}"\n', 1)
    button = button.replace('id: status\n', 'id: status\n            objectName: "statusButton"\n', 1)
    destination.write_text("""import QtQuick
import QtQuick.Controls as QQC
import QtQuick.Layouts
import "design.js" as Design
import "ThemeCatalog.js" as Catalog
import "icons/Fluent.js" as Fluent

Item {
    id: fixture
    required property var scene
    QtObject { id: top; property point floatingGeometry: Qt.point(0, 8) }
    QtObject { id: content; property var item: null }
    MotionStyle { id: panelMotion; theme: fixture.scene.theme; channel: "panel" }
""" + body + "\n" + button + "\n}\n", encoding="utf-8")
