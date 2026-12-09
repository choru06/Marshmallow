// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "ListSync.js" as ListSync
import "icons/Fluent.js" as Fluent

ColumnLayout {
    id: collection
    required property var theme
    property var panelWindow: null
    property var entries: []
    property int passiveStatus: 0
    property int attentionStatus: 2
    property bool showPassive: false
    // Session-local key, never a reusable application ID.
    property string detailsKey: ""
    // Count and show the same unique live objects, not provider duplicates.
    readonly property var uniqueEntries: distinctEntries(entries)
    readonly property int passiveCount: uniqueEntries.filter(item => item.status === passiveStatus).length
    readonly property int attentionCount: uniqueEntries.filter(item => item.status === attentionStatus).length
    readonly property var queryWords: words(search ? search.text : "")
    readonly property bool searching: queryWords.length > 0
    readonly property var shown: matchingEntries(uniqueEntries, queryWords, showPassive, passiveStatus, attentionStatus)
    readonly property var shownSet: new Set(shown)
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
    readonly property var rowByKey: new Map(rowRecords.map(record => [record.key, record.item]))
    property double nextRowKey: 0
    property bool rowsReady: false
    ListModel { id: rowModel }
    function itemFor(key) {
        return rowByKey.get(key) || null;
    }
    function syncShown() {
        const plan = ListSync.identityRecords(rowRecords, shown, nextRowKey);
        const next = plan.records;
        nextRowKey = plan.nextKey;
        const keys = next.map(record => record.key);
        const keySet = new Set(keys);
        // Only return focus to search if the focused row is being removed.
        for (let index = 0; index < rowRepeater.count; ++index) {
            const row = rowRepeater.itemAt(index);
            if (row && !keySet.has(row.entryKey) && (row.actionControl.activeFocus || row.menuControl.activeFocus || row.detailsFocused)) {
                search.forceActiveFocus(Qt.TabFocusReason);
                break;
            }
        }
        if (detailsKey && !keySet.has(detailsKey)) detailsKey = "";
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
            if (!row || !row.trayItem || !shownSet.has(row.trayItem)) continue;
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
    function canSecondary(item) {
        return !!item && !item.onlyMenu && typeof item.secondaryActivate === "function";
    }
    function canScroll(item) {
        return !!item && typeof item.scroll === "function";
    }
    function canDetails(item) {
        return canSecondary(item) || canScroll(item);
    }
    function liveDetailsItem(key) {
        if (!key || key !== detailsKey) return null;
        const item = itemFor(key);
        return item && shownSet.has(item) && canDetails(item) ? item : null;
    }
    function toggleDetails(key) {
        const item = itemFor(key);
        if (!item || !shownSet.has(item) || !canDetails(item)) return false;
        detailsKey = detailsKey === key ? "" : key;
        return true;
    }
    function secondary(key) {
        const item = liveDetailsItem(key);
        if (!canSecondary(item)) return false;
        item.secondaryActivate();
        return true;
    }
    function scrollStep(key, delta, horizontal) {
        const item = liveDetailsItem(key);
        if (!canScroll(item) || (delta !== 120 && delta !== -120) || typeof horizontal !== "boolean") return false;
        item.scroll(delta, horizontal);
        return true;
    }
    function menuFor(item, anchor) {
        if (!panelWindow || !item || !shownSet.has(item) || !item.hasMenu || !anchor) return;
        const point = anchor.mapToItem(null, 0, anchor.height);
        item.display(panelWindow, Math.round(point.x), Math.round(point.y));
    }
    function activate(item, anchor) {
        if (!item || !shownSet.has(item)) return;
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
                if (inputMethodComposing || !text.length
                        || (event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) { event.accepted = false; return; }
                clear();
                event.accepted = true;
            }
            Keys.onDownPressed: event => {
                if (inputMethodComposing || (event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) {
                    event.accepted = false; return;
                }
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
        ColumnLayout {
            id: entry
            required property string entryKey
            readonly property var trayItem: collection.itemFor(entryKey)
            readonly property alias actionControl: activateButton
            readonly property alias menuControl: menuButton
            readonly property bool detailsFocused: detailsButton.activeFocus || secondaryButton.activeFocus
                || verticalUp.activeFocus || verticalDown.activeFocus || horizontalLeft.activeFocus || horizontalRight.activeFocus
            Layout.fillWidth: true
            spacing: 6
            readonly property bool attention: !!trayItem && trayItem.status === collection.attentionStatus
            readonly property bool detailsOpen: collection.detailsKey === entryKey && collection.canDetails(trayItem)
            onDetailsOpenChanged: if (!detailsOpen && detailsFocused && detailsButton.visible) detailsButton.forceActiveFocus(Qt.TabFocusReason)
            GridLayout {
                id: primaryControls
                objectName: "trayPrimaryControls"
                Layout.fillWidth: true
                columns: collection.width >= 206 ? 4 : collection.width >= 102 ? 2 : 1
                columnSpacing: 6
                rowSpacing: 6
            // The icon keeps its 28px slot when a provider has no icon or
            // when attention changes. The raised sugar seal is not a button.
            Item {
                Layout.preferredWidth: 28
                Layout.preferredHeight: 28
                Accessible.ignored: true
                Image {
                    id: appIcon
                    anchors.fill: parent
                    source: entry.trayItem ? entry.trayItem.icon || "" : ""
                    sourceSize: Qt.size(56, 56)
                    asynchronous: true
                    fillMode: Image.PreserveAspectFit
                    visible: status === Image.Ready
                    Accessible.ignored: true
                }
                ShellGlyph {
                    objectName: "trayFallback-" + entry.entryKey
                    anchors.centerIn: parent
                    width: 22; height: 22
                    theme: collection.theme
                    tone: collection.theme.secondary
                    source: Fluent.urlFor("view-grid")
                    visible: appIcon.status !== Image.Ready
                    Accessible.ignored: true
                }
                Rectangle {
                    objectName: "trayAttention-" + entry.entryKey
                    visible: entry.attention
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    width: 14; height: 14; radius: 7
                    color: collection.theme.paper
                    border.width: collection.theme.highContrast === true ? 2 : 1
                    border.color: collection.theme.berry
                    Accessible.ignored: true
                    Rectangle {
                        anchors.horizontalCenter: parent.horizontalCenter
                        y: 3; width: 2; height: 5; radius: 1
                        color: collection.theme.berry
                    }
                    Rectangle {
                        anchors.horizontalCenter: parent.horizontalCenter
                        y: 9; width: 2; height: 2; radius: 1
                        color: collection.theme.berry
                    }
                }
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
                    if ((event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) {
                        event.accepted = false; return;
                    }
                    collection.focusRow(entry.entryKey, -1, false);
                    event.accepted = true;
                }
                Keys.onDownPressed: event => {
                    if ((event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) {
                        event.accepted = false; return;
                    }
                    collection.focusRow(entry.entryKey, 1, false);
                    event.accepted = true;
                }
                Keys.onEscapePressed: event => {
                    if ((event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) {
                        event.accepted = false; return;
                    }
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
                    if ((event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) {
                        event.accepted = false; return;
                    }
                    collection.focusRow(entry.entryKey, -1, true);
                    event.accepted = true;
                }
                Keys.onDownPressed: event => {
                    if ((event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) {
                        event.accepted = false; return;
                    }
                    collection.focusRow(entry.entryKey, 1, true);
                    event.accepted = true;
                }
                Keys.onEscapePressed: event => {
                    if ((event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) {
                        event.accepted = false; return;
                    }
                    collection.focusSearch();
                    event.accepted = true;
                }
                onClicked: collection.menuFor(entry.trayItem, menuButton)
            }
            TouchButton {
                id: detailsButton
                objectName: "trayDetails-" + (entry.trayItem ? (entry.trayItem.id || entry.trayItem.objectName || "") : "")
                theme: collection.theme
                Layout.preferredWidth: 48
                Layout.maximumWidth: 48
                plain: true
                text: "⋯"
                label: collection.fullTitleFor(entry.trayItem) + (entry.detailsOpen ? " 추가 동작 닫기" : " 추가 동작")
                visible: collection.canDetails(entry.trayItem)
                Accessible.checkable: true
                Accessible.checked: entry.detailsOpen
                onClicked: collection.toggleDetails(entry.entryKey)
            }
            }
            ColumnLayout {
                Layout.fillWidth: true
                visible: entry.detailsOpen
                spacing: 4
                Text {
                    Layout.fillWidth: true
                    text: collection.fullTitleFor(entry.trayItem) + " · 앱이 지원하는 경우에만 반응합니다."
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    font.family: collection.theme.fontFamily
                    font.pixelSize: collection.theme.typeScale.caption
                    color: collection.theme.secondary
                }
                TouchButton {
                    id: secondaryButton
                    objectName: "traySecondary-" + (entry.trayItem ? (entry.trayItem.id || entry.trayItem.objectName || "") : "")
                    theme: collection.theme
                    Layout.fillWidth: true
                    visible: collection.canSecondary(entry.trayItem)
                    text: "보조 동작"
                    label: collection.fullTitleFor(entry.trayItem) + " 보조 동작 (가운데 클릭)"
                    plain: true
                    onClicked: collection.secondary(entry.entryKey)
                }
                GridLayout {
                    id: scrollControls
                    objectName: "trayScrollControls"
                    Layout.fillWidth: true
                    // Four 48px touch targets must never force a narrow
                    // sheet wider than its viewport. Keep delegate order.
                    columns: collection.width >= 204 ? 4 : collection.width >= 100 ? 2 : 1
                    columnSpacing: 4
                    rowSpacing: 4
                    visible: collection.canScroll(entry.trayItem)
                    TouchButton {
                        id: verticalDown
                        objectName: "trayScrollDown"
                        theme: collection.theme
                        Layout.fillWidth: true
                        text: "↓"
                        label: collection.fullTitleFor(entry.trayItem) + " 세로 스크롤 아래"
                        plain: true
                        onClicked: collection.scrollStep(entry.entryKey,-120,false)
                    }
                    TouchButton {
                        id: verticalUp
                        objectName: "trayScrollUp"
                        theme: collection.theme
                        Layout.fillWidth: true
                        text: "↑"
                        label: collection.fullTitleFor(entry.trayItem) + " 세로 스크롤 위"
                        plain: true
                        onClicked: collection.scrollStep(entry.entryKey,120,false)
                    }
                    TouchButton {
                        id: horizontalLeft
                        objectName: "trayScrollLeft"
                        theme: collection.theme
                        Layout.fillWidth: true
                        text: "←"
                        label: collection.fullTitleFor(entry.trayItem) + " 가로 스크롤 왼쪽"
                        plain: true
                        onClicked: collection.scrollStep(entry.entryKey,-120,true)
                    }
                    TouchButton {
                        id: horizontalRight
                        objectName: "trayScrollRight"
                        theme: collection.theme
                        Layout.fillWidth: true
                        text: "→"
                        label: collection.fullTitleFor(entry.trayItem) + " 가로 스크롤 오른쪽"
                        plain: true
                        onClicked: collection.scrollStep(entry.entryKey,120,true)
                    }
                }
            }
        }
    }
}
