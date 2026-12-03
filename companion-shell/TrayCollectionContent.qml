// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts

ColumnLayout {
    id: collection
    required property var theme
    property var panelWindow: null
    property var entries: []
    property int passiveStatus: 0
    property int attentionStatus: 2
    property bool showPassive: false
    readonly property int passiveCount: entries.filter(item => item && item.status === passiveStatus).length
    readonly property int attentionCount: entries.filter(item => item && item.status === attentionStatus).length
    readonly property var shown: entries.filter(item => item && (showPassive || item.status !== passiveStatus))
    spacing: 6

    function titleFor(item) {
        return item ? String(item.title || item.tooltipTitle || item.id || item.objectName || "앱").slice(0, 80) : "앱";
    }
    function menuFor(item, anchor) {
        if (!panelWindow || !item || !entries.includes(item) || !item.hasMenu || !anchor) return;
        const point = anchor.mapToItem(null, 0, anchor.height);
        item.display(panelWindow, Math.round(point.x), Math.round(point.y));
    }
    function activate(item, anchor) {
        if (!item || !entries.includes(item)) return;
        if (item.onlyMenu) menuFor(item, anchor);
        else item.activate();
    }
    ToolLabel {
        theme: collection.theme
        Layout.fillWidth: true
        heading: true
        text: collection.attentionCount > 0 ? "확인이 필요한 앱 " + collection.attentionCount + "개" : "앱 상태"
    }
    ToolLabel {
        theme: collection.theme
        Layout.fillWidth: true
        text: collection.shown.length === 0 ? "표시할 앱이 없습니다." : "앱을 누르면 기본 동작을 실행합니다."
    }
    TouchButton {
        objectName: "trayPassiveToggle"
        theme: collection.theme
        Layout.fillWidth: true
        visible: collection.passiveCount > 0 || collection.showPassive
        text: collection.showPassive ? "대기 중인 앱 숨기기" : "대기 중인 앱 " + collection.passiveCount + "개 표시"
        Accessible.checkable: true
        Accessible.checked: collection.showPassive
        onClicked: collection.showPassive = !collection.showPassive
    }
    Repeater {
        model: collection.shown
        RowLayout {
            id: entry
            required property var modelData
            Layout.fillWidth: true
            spacing: 6
            readonly property bool attention: modelData && modelData.status === collection.attentionStatus
            Image {
                Layout.preferredWidth: 28
                Layout.preferredHeight: 28
                source: entry.modelData ? entry.modelData.icon || "" : ""
                sourceSize: Qt.size(56, 56)
                asynchronous: true
                fillMode: Image.PreserveAspectFit
                Accessible.ignored: true
            }
            TouchButton {
                id: activateButton
                objectName: "trayActivate-" + (entry.modelData ? (entry.modelData.id || entry.modelData.objectName || "") : "")
                theme: collection.theme
                Layout.fillWidth: true
                text: collection.titleFor(entry.modelData)
                label: text + (entry.attention ? ", 확인 필요" : "") + (entry.modelData && entry.modelData.onlyMenu ? ", 메뉴" : "")
                accent: entry.attention
                enabled: !!entry.modelData && (!entry.modelData.onlyMenu || (!!collection.panelWindow && entry.modelData.hasMenu))
                onClicked: collection.activate(entry.modelData, activateButton)
            }
            TouchButton {
                id: menuButton
                objectName: "trayMenu-" + (entry.modelData ? (entry.modelData.id || entry.modelData.objectName || "") : "")
                theme: collection.theme
                Layout.preferredWidth: 64
                text: "메뉴"
                label: collection.titleFor(entry.modelData) + " 메뉴"
                visible: !!entry.modelData && entry.modelData.hasMenu && !entry.modelData.onlyMenu
                enabled: !!collection.panelWindow
                onClicked: collection.menuFor(entry.modelData, menuButton)
            }
        }
    }
}
