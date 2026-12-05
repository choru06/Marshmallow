// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "templates" as Templates

// Load the optional native service only on request, and keep its content alive
// until the common disclosure has finished closing.
Templates.DisclosureSection {
    id: drawer
    property var panelWindow: null
    title: "앱 상태 보관함"
    symbol: "view-grid"
    readonly property bool retaining: expanded || reveal > 0 || effectProgress > 0
    function ensureLoaded() {
        if (nativeTray.source.toString() === "")
            nativeTray.setSource(Qt.resolvedUrl("TrayCollection.qml"),
                {theme: Qt.binding(() => drawer.theme), panelWindow: Qt.binding(() => drawer.panelWindow)});
    }
    onExpandedChanged: if (expanded) ensureLoaded()
    onRetainingChanged: if (!retaining) nativeTray.source = ""
    Component.onCompleted: {
        header.objectName = "trayDrawerToggle";
        if (expanded) ensureLoaded();
    }
    Loader {
        id: nativeTray
        Layout.fillWidth: true
        visible: status === Loader.Ready
    }
    ToolLabel {
        theme: drawer.theme
        Layout.fillWidth: true
        visible: nativeTray.status === Loader.Error
        text: "앱 상태를 불러올 수 없습니다. 기기의 기존 앱 상태 메뉴를 이용하세요."
        Accessible.role: Accessible.AlertMessage
    }
}
