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
    readonly property var queryWords: words(search ? search.text : "")
    readonly property bool searching: queryWords.length > 0
    readonly property var shown: matchingEntries(entries, queryWords, showPassive, passiveStatus, attentionStatus)
    // Keys belong to live objects, not app names or positions. A replacement
    // object gets a fresh key even if it exposes the same application ID.
    property var rowItems: ({})
    property int nextRowKey: 0
    spacing: 6

    function words(value) {
        return String(value || "").normalize("NFKC").toLowerCase().trim().split(/\s+/).filter(word => word !== "");
    }
    function matchingEntries(items, tokens, includePassive, passive, attention) {
        const matches = items.filter((item, index) => item && items.indexOf(item) === index
            && (tokens.length > 0 || includePassive || item.status !== passive)
            && tokens.every(word => words([titleFor(item), item.tooltipTitle || "", item.id || ""].join(" ")).join(" ").includes(word)));
        return matches.filter(item => item.status === attention)
            .concat(matches.filter(item => item.status !== attention));
    }
    ListModel { id: rows }
    function syncRows() {
        if (!rows || !search || !repeater) return;
        const previous = rowItems;
        const next = {};
        const keys = [];
        for (const item of shown) {
            const key = Object.keys(previous).find(key => previous[key] === item) || String(++nextRowKey);
            next[key] = item;
            keys.push(key);
        }
        // Only return focus to search if its focused row is being removed.
        for (let index = 0; index < repeater.count; ++index) {
            const row = repeater.itemAt(index);
            if (row && !keys.includes(row.rowKey) && (row.actionControl.activeFocus || row.menuControl.activeFocus)) {
                search.forceActiveFocus(Qt.TabFocusReason);
                break;
            }
        }
        rowItems = Object.assign({}, previous, next);
        ListSync.syncKeyed(rows, "rowKey", keys);
        rowItems = next;
    }
    onShownChanged: syncRows()
    Component.onCompleted: syncRows()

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
    RowLayout {
        Layout.fillWidth: true
        spacing: 6
        ToolField {
            id: search
            objectName: "traySearch"
            theme: collection.theme
            label: "앱 상태 검색"
            placeholderText: "앱 이름 검색"
            Keys.onEscapePressed: event => {
                if (inputMethodComposing || !text.length) { event.accepted = false; return; }
                clear();
                event.accepted = true;
            }
            Keys.onDownPressed: event => {
                if (inputMethodComposing) { event.accepted = false; return; }
                for (let index = 0; index < repeater.count; ++index) {
                    const row = repeater.itemAt(index);
                    if (row && row.actionControl.enabled) {
                        row.actionControl.forceActiveFocus(Qt.TabFocusReason);
                        event.accepted = true;
                        return;
                    }
                }
                event.accepted = false;
            }
        }
        TouchButton {
            objectName: "traySearchClear"
            theme: collection.theme
            Layout.preferredWidth: 48
            baseHeight: 48
            plain: true
            text: "×"
            label: "앱 상태 검색 지우기"
            visible: search.text.length > 0
            onClicked: {
                search.forceActiveFocus(Qt.TabFocusReason);
                search.clear();
            }
        }
    }
    ToolLabel {
        objectName: "trayResultMessage"
        theme: collection.theme
        Layout.fillWidth: true
        text: collection.searching
            ? (collection.shown.length ? "검색 결과 " + collection.shown.length + "개" : "일치하는 앱이 없습니다.")
            : collection.shown.length === 0 ? "표시할 앱이 없습니다." : "앱을 누르면 기본 동작을 실행합니다."
    }
    TouchButton {
        objectName: "trayPassiveToggle"
        theme: collection.theme
        Layout.fillWidth: true
        visible: !collection.searching && (collection.passiveCount > 0 || collection.showPassive)
        text: collection.showPassive ? "대기 중인 앱 숨기기" : "대기 중인 앱 " + collection.passiveCount + "개 표시"
        Accessible.checkable: true
        Accessible.checked: collection.showPassive
        onClicked: collection.showPassive = !collection.showPassive
    }
    Repeater {
        id: repeater
        model: rows
        RowLayout {
            id: entry
            required property string rowKey
            readonly property var modelData: collection.rowItems[rowKey] || null
            readonly property alias actionControl: activateButton
            readonly property alias menuControl: menuButton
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
