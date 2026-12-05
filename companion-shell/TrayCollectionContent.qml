// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "ListSync.js" as ListSync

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

    // Use session-local object identity, not app titles or reusable service IDs.
    // A replacement object must never inherit an old button's in-flight action.
    property var rowRecords: []
    property int nextRowKey: 0
    property bool rowsReady: false
    ListModel { id: rowModel }
    function itemFor(key) {
        const record = rowRecords.find(record => record.key === key);
        return record ? record.item : null;
    }
    function syncShown() {
        const next = [];
        for (const item of shown) {
            const existing = rowRecords.find(record => record.item === item);
            if (!next.some(record => record.item === item))
                next.push(existing || {key: String(++nextRowKey), item: item});
        }
        // Publish the lookup before inserting delegates; rows which stay keep
        // their key and therefore their controls, focus and pressed state.
        if (next.length !== rowRecords.length || next.some((record, index) => record !== rowRecords[index]))
            rowRecords = next;
        ListSync.syncKeyed(rowModel, "entryKey", next.map(record => record.key));
    }
    onShownChanged: if (rowsReady) syncShown()
    Component.onCompleted: {
        rowsReady = true;
        syncShown();
    }

    function titleFor(item) {
        return item ? String(item.title || item.tooltipTitle || item.id || item.objectName || "앱").slice(0, 80) : "앱";
    }
    function menuFor(item, anchor) {
        if (!panelWindow || !item || !shown.includes(item) || !item.hasMenu || !anchor) return;
        const point = anchor.mapToItem(null, 0, anchor.height);
        item.display(panelWindow, Math.round(point.x), Math.round(point.y));
    }
    function activate(item, anchor) {
        if (!item || !shown.includes(item)) return;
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
        model: rowModel
        RowLayout {
            id: entry
            required property string entryKey
            readonly property var trayItem: collection.itemFor(entryKey)
            Layout.fillWidth: true
            spacing: 6
            readonly property bool attention: !!trayItem && trayItem.status === collection.attentionStatus
            Image {
                Layout.preferredWidth: 28
                Layout.preferredHeight: 28
                source: entry.trayItem ? entry.trayItem.icon || "" : ""
                sourceSize: Qt.size(56, 56)
                asynchronous: true
                fillMode: Image.PreserveAspectFit
                Accessible.ignored: true
            }
            TouchButton {
                id: activateButton
                objectName: "trayActivate-" + (entry.trayItem ? (entry.trayItem.id || entry.trayItem.objectName || "") : "")
                theme: collection.theme
                Layout.fillWidth: true
                text: collection.titleFor(entry.trayItem)
                label: text + (entry.attention ? ", 확인 필요" : "") + (entry.trayItem && entry.trayItem.onlyMenu ? ", 메뉴" : "")
                accent: entry.attention
                enabled: !!entry.trayItem && (!entry.trayItem.onlyMenu || (!!collection.panelWindow && entry.trayItem.hasMenu))
                onClicked: collection.activate(entry.trayItem, activateButton)
            }
            TouchButton {
                id: menuButton
                objectName: "trayMenu-" + (entry.trayItem ? (entry.trayItem.id || entry.trayItem.objectName || "") : "")
                theme: collection.theme
                Layout.preferredWidth: 64
                text: "메뉴"
                label: collection.titleFor(entry.trayItem) + " 메뉴"
                visible: !!entry.trayItem && entry.trayItem.hasMenu && !entry.trayItem.onlyMenu
                enabled: !!collection.panelWindow
                onClicked: collection.menuFor(entry.trayItem, menuButton)
            }
        }
    }
}
