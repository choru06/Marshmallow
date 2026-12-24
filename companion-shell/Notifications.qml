pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "NotificationPolicy.js" as Policy
import "ListSync.js" as ListSync
import "MascotExpression.js" as Expression
import "NotificationPresentation.js" as Presentation

// Everything that has arrived and was not dismissed, newest first.
Item {
    id: page
    required property var stateModel
    readonly property var theme: stateModel.theme
    readonly property var center: stateModel.notify
    readonly property var notes: center ? center.list : []
    readonly property bool timedQuietAvailable: !!center && typeof center.startTemporaryQuiet === "function"
        && typeof center.stopTemporaryQuiet === "function"
    readonly property bool timedQuietActive: timedQuietAvailable && center.temporaryQuietRemaining > 0
    property string selectedApp: ""
    property bool searchOpen: false
    property bool unreadOnly: false
    readonly property var readOrder: center ? center.readOrder : null
    readonly property var arrivalOrder: center ? center.arrivalOrder : null
    readonly property bool readAvailable: !!center && typeof center.markRead === "function" && readOrder != null
    onReadAvailableChanged: if (!readAvailable && unreadOnly) unreadOnly = false
    onReadOrderChanged: if (unreadOnly) syncRows()
    onArrivalOrderChanged: if (unreadOnly) syncRows()
    onUnreadOnlyChanged: {
        if (clearButton) clearButton.resetConfirmation();
        syncRows();
    }
    property bool historyReady: false
    readonly property bool supportsAppMute: !!center && typeof center.setAppMuted === "function"
        && Array.isArray(center.mutedApps)
    readonly property var mutedApps: supportsAppMute ? center.mutedApps : []
    readonly property bool selectedMuted: mutedApps.includes(selectedApp)
    readonly property bool selectedMuteEligible: supportsAppMute && !!Policy.muteKey(selectedApp)
        && (selectedMuted || history.entries.some(entry=>Policy.muteKey(entry.note.appName) === selectedApp))
    onMutedAppsChanged: if (historyReady) syncHistory()
    function muteIntent() {
        if (!visible || searchOpen || !selectedMuteEligible
                || (!selectedMuted && mutedApps.length >= Policy.mutedAppLimit)) return null;
        return {owner:center, app:selectedApp, muted:selectedMuted};
    }
    function sameMuteIntent(a,b) {
        return !!a && !!b && a.owner===b.owner && a.app===b.app && a.muted===b.muted;
    }
    readonly property var muteGate: ({active:false})
    function muteIntentCurrent(expected) {
        return !!expected && expected===muteButton.currentIntent && sameMuteIntent(expected,muteIntent());
    }
    function toggleSelectedMute(expected) {
        if (muteGate.active) return;
        muteGate.active=true;
        try {
            // Consuming the press can notify observers synchronously as well.
            muteButton.heldIntent = null;
            if (!muteIntentCurrent(expected)) return;
            if (expected.muted && !history.apps[expected.app] && muteButton.activeFocus)
                searchButton.forceActiveFocus(Qt.TabFocusReason);
            // Focus observers can synchronously retire the presentation, even
            // if the original app, service and mute state later return.
            if (!muteIntentCurrent(expected)) return;
            expected.owner.setAppMuted(expected.app,!expected.muted);
        } finally { muteGate.active=false; }
    }
    readonly property var historyBuilder: Policy.createHistoryBuilder()
    readonly property var history: historyBuilder(notes, searchOpen, searchOpen ? center : null, !searchOpen || visible)
    // Rows are keyed by notification, so an arrival or a dismissal only adds or
    // removes its own card. The others keep their delegate, swipe and scroll position.
    readonly property var noteByKey: Object.create(null)
    function noteFor(key) { return noteByKey[key] || null; }
    function syncHistory() {
        const apps = Array.from(new Set(Object.keys(history.apps).concat(mutedApps))).sort((a, b) => a.localeCompare(b));
        const values = Object.create(null);
        values[""] = {caption: "전체 (" + history.entries.length + ")"};
        for (const app of apps) values[app] = {caption: app + " (" + (history.apps[app] || 0) + ")"
            + (mutedApps.includes(app) ? " · 팝업 꺼짐" : "")};
        ListSync.syncKeyed(filters, "app", [""].concat(apps), values);

        // Keep removed notes available until their rows have been removed.
        Object.assign(noteByKey, history.byKey);
        if (selectedApp && !history.apps[selectedApp] && !mutedApps.includes(selectedApp)) selectedApp = "";
        else syncRows();
        for (const key of Object.keys(noteByKey)) if (!history.byKey[key]) delete noteByKey[key];
    }
    function syncRows() {
        const terms = searchOpen && searchField ? Policy.searchTerms(searchField.text) : [];
        if (!rows || !history || !history.entries) return;
        const entries = Policy.filterHistory(history.entries, selectedApp, terms,
            unreadOnly, arrivalOrder, readOrder);
        const keys = entries.map(entry => entry.key);
        // Restore focus before a disappearing delegate is removed. Keep a
        // surviving card focused even when a new notification changes its index.
        restoreRemovedHistoryFocus(keys);
        ListSync.syncKeyed(rows, "noteKey", keys);
    }
    function restoreRemovedHistoryFocus(keys) {
        if (!historyReady || !visible || stateModel.page !== "notifications" || !list || !list.activeFocus) return false;
        for (let item = page.Window.activeFocusItem; item && item !== list; item = item.parent) {
            if (typeof item.noteKey !== "string") continue;
            if (keys.includes(item.noteKey)) return false;
            const target = unreadOnly && unreadToggle.visible && unreadToggle.enabled ? unreadToggle
                : searchOpen && searchField.visible && searchField.enabled ? searchField : searchButton;
            target.forceActiveFocus(Qt.TabFocusReason);
            return true;
        }
        return false;
    }
    function openSearch() {
        clearButton.resetConfirmation();
        searchOpen = true;
        searchField.forceActiveFocus(Qt.TabFocusReason);
    }
    function focusHistoryRow(index) {
        if (!Number.isInteger(index) || index < 0 || index >= list.count) return false;
        // Resolve the current delegate after scrolling; never retain a row
        // across filtering, a dismissal, or a delivery from another output.
        list.positionViewAtIndex(index, ListView.Contain);
        list.forceLayout();
        const row = list.itemAtIndex(index);
        return !!row && row.focusHistorySurface();
    }
    function stepHistoryRow(index, key, direction) {
        // A delegate's index can change during a keyed model update. Never
        // navigate from an index that no longer identifies the focused card.
        if (!Number.isInteger(index) || index < 0 || index >= rows.count
                || rows.get(index).noteKey !== key || (direction !== -1 && direction !== 1)) return false;
        if (direction === -1 && index === 0 && searchOpen) {
            searchField.forceActiveFocus(Qt.TabFocusReason);
            return true;
        }
        return focusHistoryRow(index + direction);
    }
    function clearSearch() {
        if (searchField.inputMethodComposing) Qt.inputMethod.reset();
        searchField.clear();
        searchField.forceActiveFocus(Qt.TabFocusReason);
    }
    function closeSearch() {
        if (searchField.inputMethodComposing) Qt.inputMethod.reset();
        searchField.clear();
        searchOpen = false;
        searchButton.forceActiveFocus(Qt.TabFocusReason);
    }
    function handleEscape(event) {
        if (clearButton.armed) clearButton.resetConfirmation();
        else if (searchOpen) {
            // Leave composition to the input method; do not close the sheet.
            if (!searchField.inputMethodComposing) {
                if (searchField.text.length) clearSearch();
                else closeSearch();
            }
        } else if (unreadOnly) {
            unreadOnly = false;
            if (unreadToggle.visible) unreadToggle.forceActiveFocus(Qt.TabFocusReason);
            else searchButton.forceActiveFocus(Qt.TabFocusReason);
        } else { event.accepted = false; return; }
        event.accepted = true;
    }
    // The confirmation belongs to one presentation, not just matching
    // delivery IDs. Replacing the scope retires it even if it returns later.
    readonly property var clearScope: ({owner:center, app:selectedApp,
        available:visible && !searchOpen && !unreadOnly && !!center})
    readonly property var clearGate: ({dismissing:false})
    onClearScopeChanged: if (clearButton && clearButton.armed) clearButton.resetConfirmation()
    readonly property var clearTargets: Policy.clearTargets(history.entries, selectedApp, arrivalOrder)
    readonly property var unreadTargets: readAvailable && !(searchOpen && searchField.inputMethodComposing)
        ? Policy.unreadActionTargets(history.entries, selectedApp, searchOpen,
            searchOpen ? searchField.text : "", arrivalOrder, readOrder) : []
    // A bulk acknowledgement belongs to one displayed scope, even if a
    // different scope happens to contain exactly the same deliveries.
    readonly property var readScope: ({owner:center, app:selectedApp, search:searchOpen,
        query:searchOpen ? searchField.text : "", unread:unreadOnly,
        available:visible && readAvailable && !(searchOpen && searchField.inputMethodComposing)})
    readonly property var readGate: ({active:false})
    onReadScopeChanged: {
        if (markReadButton && markReadButton.pressedIntent)
            markReadButton.pressedIntent = {scope:null, targets:[]};
    }
    function readScopeCurrent(expected) {
        return !!expected && expected===readScope && expected.available
            && expected.owner===center && expected.app===selectedApp
            && expected.search===searchOpen && expected.unread===unreadOnly
            && expected.query===(searchOpen ? searchField.text : "")
            && visible && readAvailable && !(searchOpen && searchField.inputMethodComposing);
    }
    function markSelectionRead(targets, expected) {
        if (readGate.active || !readScopeCurrent(expected) || !targets.length
                || !Policy.sameClearTargets(targets, unreadTargets)) return;
        readGate.active=true;
        try {
            if (markReadButton.activeFocus) {
                if (searchOpen) searchField.forceActiveFocus(Qt.TabFocusReason);
                else if (unreadOnly && unreadToggle.visible) unreadToggle.forceActiveFocus(Qt.TabFocusReason);
                else searchButton.forceActiveFocus(Qt.TabFocusReason);
            }
            // Focus observers may replace the scope or deliveries synchronously.
            if (!readScopeCurrent(expected) || !Policy.sameClearTargets(targets, unreadTargets)) return;
            expected.owner.markRead(targets);
        } finally { readGate.active=false; }
    }
    function clearScopeCurrent(expected) {
        return !!expected && expected===clearScope && expected.available
            && expected.owner===center && expected.app===selectedApp
            && visible && !searchOpen && !unreadOnly;
    }
    function clearSelection(targets, expectedScope) {
        if (clearGate.dismissing || !clearScopeCurrent(expectedScope)
                || !Policy.sameClearTargets(targets,clearTargets)) return;
        clearGate.dismissing=true;
        try {
            // Each dismissal can synchronously change the scope or replace a
            // later delivery. Never continue a retired presentation.
            for (const target of targets) {
                if (!clearScopeCurrent(expectedScope)) break;
                const current = clearTargets.find(entry => entry.key === target.key);
                if (Policy.sameClearTarget(target,current) && current.note) current.note.dismiss();
            }
        } finally { clearGate.dismissing=false; }
    }
    onClearTargetsChanged: {
        if (clearButton && clearButton.armed && !Policy.sameClearTargets(clearButton.confirmedTargets, clearTargets))
            clearButton.resetConfirmation();
    }
    onHistoryChanged: syncHistory()
    onSelectedAppChanged: {
        clearButton.resetConfirmation();
        syncRows();
    }
    Keys.onEscapePressed: event => page.handleEscape(event)
    Shortcut {
        sequence: "Ctrl+F"
        autoRepeat: false
        enabled: page.visible && page.stateModel.page === "notifications"
            && !searchField.inputMethodComposing
        onActivated: {
            page.openSearch();
            searchField.selectAll();
        }
    }
    // Opening the history drops entries older than the chosen retention
    // (알림 보관 기간) before they are shown, even after a suspended timer.
    function checkRetention() {
        if (historyReady && visible && center && typeof center.checkRetention === "function")
            center.checkRetention();
    }
    onVisibleChanged: checkRetention()
    Component.onCompleted: {
        syncHistory();
        historyReady = true;
        emptyPose.settle();
        checkRetention();
    }
    ListModel { id: rows }
    ListModel { id: filters }
    MotionStyle { id: historyMotion; theme: page.theme; channel: "notifications" }
    DisclosureMotion {
        id: searchPose
        objectName: "notificationSearchTransition"
        style: historyMotion
        shown: page.searchOpen
        reserveOnOpen: true
    }
    MotionTransition {
        id: emptyPose
        objectName: "notificationEmptyTransition"
        style: historyMotion
        shown: page.historyReady && rows.count === 0
        animateOnCompleted: false
        entryX: 0
        entryY: Math.min(8, historyMotion.travel)
        entryScale: historyMotion.spatial ? 0.96 : 1
        exitX: 0
        exitY: entryY
        exitScale: entryScale
    }
    readonly property real muteFilterSpace: muteButton.visible ? muteButton.implicitHeight + 12 : 0
    readonly property real unreadFilterSpace: readingTools.visible ? readingTools.implicitHeight + 12 : 0
    readonly property real timedQuietSpace: timedQuietPanel.visible ? timedQuietPanel.implicitHeight + 12 : 0
    implicitHeight: Math.max((searchOpen ? 260 : 190) + unreadFilterSpace + muteFilterSpace + timedQuietSpace,
        Math.min(520, list.contentHeight + 60
        + (filterBar.visible ? filterBar.height + 12 : 0) + (searchSlot.visible ? searchSlot.implicitHeight + 12 : 0)
        + unreadFilterSpace + muteFilterSpace + timedQuietSpace))

    ColumnLayout {
        anchors.fill: parent
        spacing: 12
        Item {
            id: searchSlot
            objectName: "notificationSearchSlot"
            // Opening reserves final layout space before focus enters it.
            // Closing retains the paint while blocking all search input.
            readonly property real closingProgress: searchPose.progress
            Layout.fillWidth: true
            implicitHeight: searchBar.implicitHeight * searchPose.progress
            visible: searchPose.paintVisible
            enabled: page.searchOpen
            clip: !page.searchOpen
            RowLayout {
                id: searchBar
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                enabled: page.searchOpen
                opacity: searchPose.paintOpacity
                transformOrigin: Item.Top
                scale: searchPose.paintScale
                transform: Translate { y: searchPose.paintY }
                spacing: 8
                ToolField {
                    id: searchField
                    objectName: "notificationSearch"
                    theme: page.theme
                    Layout.minimumWidth: 48
                    maximumLength: 120
                    label: "알림 검색"
                    placeholderText: "알림 검색"
                    onTextChanged: if (page.searchOpen) page.syncRows()
                    Keys.onEscapePressed: event => page.handleEscape(event)
                    Keys.onDownPressed: event => {
                        event.accepted = !inputMethodComposing && event.modifiers === Qt.NoModifier
                            && page.focusHistoryRow(0);
                    }
                }
                TouchButton {
                    objectName: "notificationClearSearch"
                    theme: page.theme
                    symbol: "dismiss"
                    label: "검색어 지우기"
                    enabled: searchField.text.length > 0
                    Layout.preferredWidth: 48
                    onClicked: page.clearSearch()
                }
            }
        }
        ColumnLayout {
            id: timedQuietPanel
            Layout.fillWidth: true
            spacing: 4
            visible: page.timedQuietAvailable
            readonly property bool choosingDuration: page.timedQuietAvailable
                && !page.timedQuietActive && page.center.quiet !== true
            Text {
                Layout.fillWidth: true
                visible: timedQuietPanel.choosingDuration
                text: "임시 방해 금지"
                color: page.theme.secondary
                font.family: page.theme.fontFamily
                font.pixelSize: page.theme.typeScale.caption
                Accessible.role: Accessible.StaticText
            }
            GridLayout {
                Layout.fillWidth: true
                columns: timedQuietPanel.choosingDuration ? (width >= 210 ? 4 : 2) : 1
                columnSpacing: 6
                rowSpacing: 6
                TouchButton {
                    objectName: "notificationQuiet15"
                    theme: page.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    baseHeight: 48
                    visible: timedQuietPanel.choosingDuration
                    text: "15분"
                    label: "15분 방해 금지"
                    onClicked: {
                        if (!timedQuietPanel.choosingDuration) return;
                        if (activeFocus) timedQuietButton.forceActiveFocus(Qt.TabFocusReason);
                        page.center.startTemporaryQuiet(15);
                    }
                }
                TouchButton {
                    objectName: "notificationQuiet30"
                    theme: page.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    baseHeight: 48
                    visible: timedQuietPanel.choosingDuration
                    text: "30분"
                    label: "30분 방해 금지"
                    onClicked: {
                        if (!timedQuietPanel.choosingDuration) return;
                        if (activeFocus) timedQuietButton.forceActiveFocus(Qt.TabFocusReason);
                        page.center.startTemporaryQuiet(30);
                    }
                }
                TouchButton {
                    id: timedQuietButton
                    objectName: "notificationTimedQuiet"
                    theme: page.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    baseHeight: 48
                    enabled: page.timedQuietAvailable && (page.timedQuietActive || page.center.quiet !== true)
                    symbol: timedQuietPanel.choosingDuration ? "" : "moon"
                    accent: page.timedQuietActive
                    text: page.timedQuietActive ? "임시 해제 · " + page.center.temporaryQuietRemaining + "분"
                        : page.center && page.center.quiet === true ? "방해 금지 켜짐" : "1시간"
                    label: page.timedQuietActive ? "임시 방해 금지 해제, " + page.center.temporaryQuietRemaining + "분 남음"
                        : timedQuietPanel.choosingDuration ? "1시간 방해 금지" : text
                    disabledReason: "제어 센터에서 방해 금지를 끌 수 있습니다."
                    // One control changes meaning when another output starts or
                    // ends quiet mode. A held gesture must not follow that change.
                    property var heldIntent: null
                    property bool invalidated: false
                    readonly property var liveIntent: ({center:page.center,
                        until:page.center ? page.center.temporaryQuietUntil : 0,
                        active:page.timedQuietActive, allowed:visible && enabled
                            && page.stateModel.page==="notifications"})
                    onLiveIntentChanged: if (heldIntent && !Policy.sameQuietIntent(heldIntent,liveIntent)) invalidated=true
                    onPressed: { heldIntent=liveIntent; invalidated=!liveIntent.allowed; }
                    onCanceled: { heldIntent=null; invalidated=false; }
                    onClicked: {
                        const valid=!invalidated && (!heldIntent || Policy.sameQuietIntent(heldIntent,liveIntent));
                        heldIntent=null; invalidated=false;
                        if (!valid || !liveIntent.allowed) return;
                        if (page.timedQuietActive) page.center.stopTemporaryQuiet();
                        else if (timedQuietPanel.choosingDuration) page.center.startTemporaryQuiet(60);
                    }
                }
                TouchButton {
                    objectName: "notificationQuiet120"
                    theme: page.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    baseHeight: 48
                    visible: timedQuietPanel.choosingDuration
                    text: "2시간"
                    label: "2시간 방해 금지"
                    onClicked: {
                        if (!timedQuietPanel.choosingDuration) return;
                        if (activeFocus) timedQuietButton.forceActiveFocus(Qt.TabFocusReason);
                        page.center.startTemporaryQuiet(120);
                    }
                }
            }
        }
        GridLayout {
            id: readingTools
            Layout.fillWidth: true
            visible: page.readAvailable && (page.notes.length > 0 || page.unreadOnly)
            columns: width >= unreadToggle.implicitWidth + markReadButton.implicitWidth + columnSpacing ? 2 : 1
            columnSpacing: 8
            rowSpacing: 4
            TouchButton {
                id: unreadToggle
                objectName: "notificationUnreadToggle"
                theme: page.theme
                Layout.fillWidth: true
                baseHeight: 48
                accent: page.unreadOnly
                plain: !page.unreadOnly
                text: "새 알림만"
                symbol: page.unreadOnly ? "check" : ""
                label: "새 알림만 보기"
                Accessible.role: Accessible.CheckBox
                Accessible.checkable: true
                Accessible.checked: page.unreadOnly
                Accessible.onToggleAction: if (visible && enabled) page.unreadOnly = !page.unreadOnly
                onClicked: page.unreadOnly = !page.unreadOnly
            }
            TouchButton {
                id: markReadButton
                objectName: "notificationMarkRead"
                theme: page.theme
                Layout.fillWidth: true
                baseHeight: 48
                visible: page.unreadTargets.length > 0
                text: (page.searchOpen ? "검색 결과 읽음" : "읽음 처리") + " · " + page.unreadTargets.length + "개"
                label: (page.searchOpen ? "검색 결과의 " : page.selectedApp ? "이 앱의 " : "모든 ")
                    + "새 알림 " + page.unreadTargets.length + "개 읽음 처리"
                // Retire a held acknowledgement when its displayed scope changes.
                property var pressedIntent: null
                readonly property var activationGate: ({active:false})
                onPressed: pressedIntent = {scope:page.readScope, targets:page.unreadTargets.slice()}
                onCanceled: pressedIntent = null
                onClicked: {
                    if (activationGate.active) return;
                    activationGate.active=true;
                    try {
                        const intent = pressedIntent === null
                            ? {scope:page.readScope, targets:page.unreadTargets.slice()} : pressedIntent;
                        pressedIntent = null;
                        page.markSelectionRead(intent.targets,intent.scope);
                    } finally { activationGate.active=false; }
                }
            }
        }
        Flickable {
            id: filterBar
            objectName: "notificationFilters"
            readonly property int focusMargin: 3
            Layout.fillWidth: true
            Layout.preferredHeight: 48 + 2 * focusMargin
            visible: filters.count > (page.supportsAppMute ? 1 : 2) || page.selectedApp !== ""
            contentWidth: chips.width + 2 * focusMargin
            contentHeight: height
            flickableDirection: Flickable.HorizontalFlick
            boundsBehavior: Flickable.StopAtBounds
            clip: true
            ScrollIndicator.horizontal: ScrollIndicator {}

            function revealChip(chip) {
                const end = chip.x + chip.width + 2 * focusMargin;
                if (chip.x < contentX) contentX = chip.x;
                else if (end > contentX + width) contentX = end - width;
            }
            WheelHandler {
                target: null
                acceptedDevices: PointerDevice.Mouse
                onWheel: event => {
                    const delta = event.pixelDelta.x || event.pixelDelta.y || (event.angleDelta.x || event.angleDelta.y) / 2;
                    const next = Math.max(0, Math.min(filterBar.contentWidth - filterBar.width, filterBar.contentX - delta));
                    event.accepted = next !== filterBar.contentX;
                    if (event.accepted) filterBar.contentX = next;
                }
            }
            Row {
                id: chips
                x: filterBar.focusMargin
                y: filterBar.focusMargin
                spacing: 6
                Repeater {
                    model: filters
                    TouchButton {
                        id: chip
                        required property string app
                        required property string caption
                        objectName: app ? "notificationFilter_" + app : "notificationFilterAll"
                        theme: page.theme
                        baseHeight: 48
                        plain: !accent
                        curve: Math.min(12, page.theme.radius)
                        width: Math.min(implicitWidth, Math.max(48, filterBar.width - 2 * filterBar.focusMargin))
                        text: caption
                        accent: page.selectedApp === app
                        Accessible.role: Accessible.RadioButton
                        Accessible.checkable: true
                        Accessible.checked: accent
                        Accessible.onToggleAction: page.selectedApp = app
                        onClicked: page.selectedApp = app
                        onActiveFocusChanged: if (activeFocus) filterBar.revealChip(chip)
                        onWidthChanged: if (activeFocus) filterBar.revealChip(chip)
                        function activateFromKey(event) {
                            event.accepted = true;
                            if (!event.isAutoRepeat) click();
                        }
                        Keys.onReturnPressed: event => activateFromKey(event)
                        Keys.onEnterPressed: event => activateFromKey(event)
                    }
                }
            }
        }
        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            ListView {
                id: list
                objectName: "notificationHistory"
                anchors.fill: parent
                clip: true
                spacing: 8
                // Filtering and clearing can remove rows before offscreen cards finish incubating.
                cacheBuffer: 0
                boundsBehavior: Flickable.StopAtBounds
                flickableDirection: Flickable.VerticalFlick
                // Layout remains at its final coordinates. ToastCard animates only its
                // painted surface when a sibling moves, so input never follows a tween.
                model: rows
                ScrollIndicator.vertical: ScrollIndicator {}
                delegate: ToastCard {
                    id: historyCard
                    required property string noteKey
                    required property int index
                    Keys.onUpPressed: event => {
                        event.accepted = historyCard.historySurfaceFocused && event.modifiers === Qt.NoModifier
                            && page.stepHistoryRow(index, noteKey, -1);
                    }
                    Keys.onDownPressed: event => {
                        event.accepted = historyCard.historySurfaceFocused && event.modifiers === Qt.NoModifier
                            && page.stepHistoryRow(index, noteKey, 1);
                    }
                    width: list.width
                    theme: page.theme
                    center: page.center
                    note: page.noteFor(noteKey)
                    historyCopyEnabled: true
                    historyReadEnabled: page.readAvailable
                    when: (page.center.readOrder && Policy.isUnread(note, page.center.arrivalOrder, page.center.readOrder)
                        ? "새 알림 · " : "") + page.center.age(note, page.stateModel.clock.date)
                    onCloseRequested: historyCard.note.dismiss()
                    onSwiped: historyCard.note.dismiss()
                    // The sheet closes only when the tap opened something in the app.
                    onActivated: if (historyCard.hasDefaultAction) page.stateModel.page = ""
                }
            }
            // The empty state is an overlay, not ListView content: list
            // delegates, scroll offsets and hit coordinates are untouched.
            Item {
                id: emptyLayer
                objectName: "notificationEmptyLayer"
                anchors.fill: parent
                readonly property bool hintFits: emptyHint.text !== "" && height >= emptyMessage.implicitHeight + emptyHint.implicitHeight + 14
                readonly property real hintBand: hintFits ? emptyHint.implicitHeight + 6 : 0
                readonly property real blockHeight: emptyMessage.implicitHeight + hintBand
                    + (resting.visible ? resting.height + 12 : 0)
                readonly property real blockTop: Math.max(0, (height - blockHeight) / 2)
                visible: emptyPose.shown || emptyPose.running
                opacity: emptyPose.fadeAmount
                transformOrigin: Item.Center
                scale: historyMotion.spatial ? emptyPose.poseScale : 1
                transform: Translate { y: historyMotion.spatial ? emptyPose.poseY : 0 }
                Mascot {
                    id: resting
                    objectName: "notificationEmptyMascot"
                    visible: (!page.searchOpen || list.height >= height + 48)
                        && parent.height >= height + 12 + emptyMessage.implicitHeight + parent.hintBand
                    presentationActive: emptyPose.shown
                    anchors.horizontalCenter: parent.horizontalCenter
                    y: parent.blockTop
                    theme: page.theme
                    mood: Expression.notificationMood(page.searchOpen && Policy.searchTerms(searchField.text).length > 0,
                        page.unreadOnly, page.selectedMuted,
                        page.selectedApp ? page.history.apps[page.selectedApp] || 0 : page.history.entries.length)
                }
                Text {
                    id: emptyMessage
                    anchors.horizontalCenter: parent.horizontalCenter
                    y: parent.blockTop + (resting.visible ? resting.height + 12 : 0)
                    width: Math.max(0, parent.width - 16)
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.Wrap
                    objectName: "notificationEmptyMessage"
                    Accessible.ignored: !emptyPose.shown
                    text: page.searchOpen && searchField.inputMethodComposing ? "검색어를 입력하는 중입니다."
                        : page.searchOpen && Policy.searchTerms(searchField.text).length
                        ? "검색 결과가 없습니다."
                        : page.unreadOnly ? "읽지 않은 알림이 없습니다." : page.selectedMuted
                        ? "팝업을 끈 앱입니다. 새 알림은 이력에 남습니다." : "새 알림이 없습니다."
                    color: page.theme.secondary
                    font.family: page.theme.fontFamily
                    font.variableAxes: page.theme.fontAxes(Font.Normal)
                    font.pixelSize: page.theme.typeScale.body
                }
                Text {
                    id: emptyHint
                    objectName: "notificationEmptyHint"
                    anchors.horizontalCenter: parent.horizontalCenter
                    y: emptyMessage.y + emptyMessage.height + 6
                    width: emptyMessage.width
                    visible: parent.hintFits
                    text: Presentation.emptyHint(page.searchOpen && Policy.searchTerms(searchField.text).length > 0,
                        page.searchOpen && searchField.inputMethodComposing, page.unreadOnly,
                        page.selectedApp !== "", page.selectedMuted, page.searchOpen)
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    horizontalAlignment: Text.AlignHCenter
                    font.family: page.theme.fontFamily
                    font.variableAxes: page.theme.fontAxes(Font.Normal)
                    font.pixelSize: page.theme.typeScale.caption
                    color: page.theme.secondary
                    Accessible.ignored: !visible || !emptyPose.shown
                }
            }
        }
        TouchButton {
            id: muteButton
            objectName: "notificationAppMute"
            theme: page.theme
            Layout.fillWidth: true
            visible: !page.searchOpen && page.selectedMuteEligible
            enabled: page.selectedMuted || page.mutedApps.length < Policy.mutedAppLimit
            disabledReason: "32개까지 팝업을 끌 수 있습니다. 다른 앱의 팝업을 먼저 켜세요."
            text: page.selectedMuted ? "팝업 켜기" : "팝업 끄기"
            label: page.selectedApp + " " + text
            accent: page.selectedMuted
            Accessible.checkable: true
            Accessible.checked: page.selectedMuted
            // A held contact owns the displayed app and requested direction.
            property var heldIntent: null
            // A new object represents a new presentation. Do not recreate it
            // for unrelated history or muted-app changes while still enabled.
            readonly property var currentIntent: visible && enabled ? ({owner:page.center, app:page.selectedApp, muted:page.selectedMuted}) : null
            onPressed: heldIntent = currentIntent || {retired:true}
            onCurrentIntentChanged: {
                if (heldIntent && !heldIntent.retired && heldIntent !== currentIntent)
                    heldIntent = {retired:true};
            }
            onCanceled: heldIntent = null
            onClicked: {
                const expected = heldIntent === null ? currentIntent : heldIntent;
                page.toggleSelectedMute(expected);
            }
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            TouchButton {
                id: searchButton
                objectName: "notificationSearchToggle"
                theme: page.theme
                symbol: page.searchOpen ? "dismiss" : "search"
                text: page.searchOpen ? "검색 닫기" : "검색"
                label: page.searchOpen ? "검색 닫기" : "알림 검색 (Ctrl+F)"
                onClicked: page.searchOpen ? page.closeSearch() : page.openSearch()
            }
            Text {
                objectName: "notificationSearchCount"
                visible: page.searchOpen
                Layout.fillWidth: true
                text: rows.count + "개"
                textFormat: Text.PlainText
                horizontalAlignment: Text.AlignRight
                color: page.theme.secondary
                font.family: page.theme.fontFamily
                font.variableAxes: page.theme.fontAxes(Font.Normal)
                font.pixelSize: page.theme.typeScale.body
            }
            // Keep destructive bulk actions out of search mode; an individual
            // matching notification can still be dismissed in its own card.
            TouchButton {
                id: clearButton
                objectName: "notificationClearAll"
                property bool armed: false
                property var confirmedTargets: []
                property var confirmedScope: null
                readonly property var confirmationGate: ({active:false})
                readonly property string confirmText: page.selectedApp ? "이 앱 " + page.clearTargets.length + "개 지우기"
                                                                     : page.clearTargets.length + "개 모두 지우기"
                function resetConfirmation() {
                    armed = false;
                    confirmedTargets = [];
                    confirmedScope = null;
                    if (disarm) disarm.stop();
                }
                theme: page.theme
                Layout.fillWidth: true
                visible: !page.searchOpen && !page.unreadOnly && rows.count > 0
                strong: armed
                text: page.selectedApp ? confirmText + (armed ? " · 한 번 더" : "")
                                       : armed ? confirmText : "모두 지우기"
                label: armed ? confirmText + ", 한 번 더 누르면 지웁니다" : text
                onVisibleChanged: if (!visible) resetConfirmation()
                onClicked: {
                    if (confirmationGate.active) return;
                    confirmationGate.active=true;
                    try {
                        const scope=page.clearScope, current=page.clearTargets;
                        if (!page.clearScopeCurrent(scope) || !current.length) { resetConfirmation(); return; }
                        if (!armed || confirmedScope!==scope || !Policy.sameClearTargets(confirmedTargets,current)) {
                            confirmedScope=scope;
                            confirmedTargets=current;
                            armed=true;
                            if (!armed || confirmedScope!==scope || !page.clearScopeCurrent(scope)
                                    || !Policy.sameClearTargets(confirmedTargets,page.clearTargets)) {
                                resetConfirmation();
                                return;
                            }
                            disarm.restart();
                            return;
                        }
                        const targets=confirmedTargets;
                        resetConfirmation();
                        page.clearSelection(targets,scope);
                    } finally { confirmationGate.active=false; }
                }
                Timer { id: disarm; interval: 4000; onTriggered: clearButton.resetConfirmation() }
            }
        }
    }
}
