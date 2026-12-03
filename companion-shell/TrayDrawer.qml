// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts

// The native tray module is optional. Only load it on an explicit request;
// failure leaves the control center and Plasma's own tray untouched.
Group {
    id: drawer
    property var panelWindow: null
    property bool expanded: false
    onExpandedChanged: {
        if (expanded)
            nativeTray.setSource(Qt.resolvedUrl("TrayCollection.qml"), {theme: theme, panelWindow: panelWindow});
        else
            nativeTray.source = "";
    }
    ColumnLayout {
        Layout.fillWidth: true
        Layout.margins: 12
        spacing: 8
        TouchButton {
            objectName: "trayDrawerToggle"
            theme: drawer.theme
            Layout.fillWidth: true
            symbol: "view-grid"
            text: drawer.expanded ? "앱 상태 보관함 접기" : "앱 상태 보관함 펼치기"
            Accessible.checkable: true
            Accessible.checked: drawer.expanded
            onClicked: drawer.expanded = !drawer.expanded
        }
        Loader {
            id: nativeTray
            Layout.fillWidth: true
            visible: drawer.expanded && status === Loader.Ready
        }
        ToolLabel {
            theme: drawer.theme
            Layout.fillWidth: true
            visible: drawer.expanded && nativeTray.status === Loader.Error
            text: "이 Quickshell 환경에서 트레이 모듈을 사용할 수 없습니다. Plasma의 기존 트레이를 이용하세요."
            Accessible.role: Accessible.AlertMessage
        }
    }
}
