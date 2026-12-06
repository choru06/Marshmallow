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
    // Count and show the same unique live objects, not provider duplicates.
    readonly property var uniqueEntries: distinctEntries(entries)
    readonly property int passiveCount: uniqueEntries.filter(item => item.status === passiveStatus).length
    readonly property int attentionCount: uniqueEntries.filter(item => item.status === attentionStatus).length
    readonly property var queryWords: words(search ? search.text : "")
    readonly property bool searching: queryWords.length > 0
    readonly property var shown: matchingEntries(uniqueEntries, queryWords, showPassive, passiveStatus, attentionStatus)
    spacing: 6

    function words(value) {
        return String(value || "").normalize("NFKC").toLowerCase().trim().split(/\s+/).filter(word => word !== "");
    }
    function distinctEntries(items) {
        return Array.from(new Set(items.filter(item => !!item)));
    }
    // Searching also finds passive apps; apps asking for attention come first.
    function matchingEntries(items, tokens, includePassive, passive, attention) {
        const urgent = [], ordinary = [];
        for (const item of items) {
            if (!tokens.length && !includePassive && item.status === passive) continue;
            if (tokens.length) {
                // Search the original title rather than the shortened label.
                // Normalize once per entry, not once per search term.
                const candidate = words([fullTitleFor(item), item.tooltipTitle || "", item.id || ""].join(" ")).join(" ");
                if (!tokens.every(word => candidate.includes(word))) continue;
            }
            (item.status === attention ? urgent : ordinary).push(item);
        }
        return urgent.concat(ordinary);
    }

    // Use session-local object identity, not app titles or reusable service IDs.
    // A replacement object must never inherit an old button's in-flight action.
    // Search filtering and attention ordering only move or remove these rows.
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
        const keys = next.map(record => record.key);
        // Only return focus to search if the focused row is being removed.
        for (let index = 0; index < rowRepeater.count; ++index) {
            const row = rowRepeater.itemAt(index);
            if (row && !keys.includes(row.entryKey) && (row.actionControl.activeFocus || row.menuControl.activeFocus)) {
                search.forceActiveFocus(Qt.TabFocusReason);
                break;
            }
        }
        // Publish the lookup before inserting delegates; rows which stay keep
        // their key and therefore their controls, focus and pressed state.
        if (next.length !== rowRecords.length || next.some((record, index) => record !== rowRecords[index]))
            rowRecords = next;
        ListSync.syncKeyed(rowModel, "entryKey", keys);
    }
    onShownChanged: if (rowsReady) syncShown()
    Component.onCompleted: {
        rowsReady = true;
        syncShown();
    }

    // Resolve the current row by its session-local key after any attention
    // reorder. Navigation never dispatches an app action or opens its menu.
    function focusRow(key, direction, preferMenu) {
        if (direction !== -1 && direction !== 1) return false;
        let start = -1;
        if (key) {
            for (let index = 0; index < rowRepeater.count; ++index) {
                const row = rowRepeater.itemAt(index);
                if (row && row.entryKey === key) { start = index; break; }
            }
            if (start < 0) return false;
        } else if (direction < 0) return false;
        for (let index = start + direction; index >= 0 && index < rowRepeater.count; index += direction) {
            const row = rowRepeater.itemAt(index);
            if (!row || !row.trayItem || !shown.includes(row.trayItem)) continue;
            const controls = preferMenu ? [row.menuControl, row.actionControl] : [row.actionControl, row.menuControl];
            const target = controls.find(control => control.visible && control.enabled);
            if (target) {
                target.forceActiveFocus(Qt.TabFocusReason);
                return true;
            }
        }
        if (key && direction < 0) {
            search.forceActiveFocus(Qt.TabFocusReason);
            return true;
        }
        return false;
    }
    function focusSearch() {
        search.forceActiveFocus(Qt.TabFocusReason);
    }

    function fullTitleFor(item) {
        return item ? String(item.title || item.tooltipTitle || item.id || item.objectName || "앱") : "앱";
    }
    function titleFor(item) {
        const title = fullTitleFor(item);
        if (title.length <= 80) return title;
        // Keep the visual budget without splitting a UTF-16 surrogate pair.
        const end = title.charCodeAt(78);
        return title.slice(0, end >= 0xd800 && end <= 0xdbff ? 78 : 79) + "…";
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
                event.accepted = collection.focusRow("", 1, false);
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
        id: rowRepeater
        model: rowModel
        RowLayout {
            id: entry
            required property string entryKey
            readonly property var trayItem: collection.itemFor(entryKey)
            readonly property alias actionControl: activateButton
            readonly property alias menuControl: menuButton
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
                label: collection.fullTitleFor(entry.trayItem) + (entry.attention ? ", 확인 필요" : "") + (entry.trayItem && entry.trayItem.onlyMenu ? ", 메뉴" : "")
                accent: entry.attention
                enabled: !!entry.trayItem && (!entry.trayItem.onlyMenu || (!!collection.panelWindow && entry.trayItem.hasMenu))
                Keys.onUpPressed: event => {
                    collection.focusRow(entry.entryKey, -1, false);
                    event.accepted = true;
                }
                Keys.onDownPressed: event => {
                    collection.focusRow(entry.entryKey, 1, false);
                    event.accepted = true;
                }
                Keys.onEscapePressed: event => {
                    collection.focusSearch();
                    event.accepted = true;
                }
                onClicked: collection.activate(entry.trayItem, activateButton)
            }
            TouchButton {
                id: menuButton
                objectName: "trayMenu-" + (entry.trayItem ? (entry.trayItem.id || entry.trayItem.objectName || "") : "")
                theme: collection.theme
                Layout.preferredWidth: 64
                text: "메뉴"
                label: collection.fullTitleFor(entry.trayItem) + " 메뉴"
                visible: !!entry.trayItem && entry.trayItem.hasMenu && !entry.trayItem.onlyMenu
                enabled: !!collection.panelWindow
                Keys.onUpPressed: event => {
                    collection.focusRow(entry.entryKey, -1, true);
                    event.accepted = true;
                }
                Keys.onDownPressed: event => {
                    collection.focusRow(entry.entryKey, 1, true);
                    event.accepted = true;
                }
                Keys.onEscapePressed: event => {
                    collection.focusSearch();
                    event.accepted = true;
                }
                onClicked: collection.menuFor(entry.trayItem, menuButton)
            }
        }
    }
}
