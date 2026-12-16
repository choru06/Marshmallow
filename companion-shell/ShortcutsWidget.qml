// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "app-icons" as Artwork
import "ListSync.js" as ListSync
import "ShortcutsNavigation.js" as ShortcutsNavigation

ColumnLayout {
    id: widget
    MotionStyle {
        id: motion; theme: widget.theme; channel: "controls"
        onSignatureChanged: if (widget.rowsReady) {
            for (let i = 0; i < apps.count; i++) {
                const app = apps.itemAt(i);
                if (app) app.settleGlyph();
            }
        }
    }
    readonly property bool mirroredGrid: shortcutGrid.mirroredLayout

    required property var theme
    property bool compact: false
    property bool presentationActive: true
    readonly property bool inputActive: presentationActive && visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    objectName: "widgetShortcuts"
    signal launchRequested(var entry, Item source)
    signal newWindowRequested(var entry)
    signal appsRequested()

    readonly property var allEntries: {
        const result = [], seen = new Set();
        for (const id of theme.pinnedApps || []) {
            if (typeof id !== "string") continue;
            const entry = Artwork.AppIcons.exactEntries[id] || Artwork.AppIcons.entries[id.toLowerCase()];
            if (entry && !seen.has(entry.id)) {
                seen.add(entry.id);
                result.push(entry);
            }
        }
        return result;
    }
    readonly property int capacity: compact ? 4 : 6
    // Publish the page and its rows together. A capacity/count change must
    // not temporarily expose an empty page or destroy the focused delegate.
    property var pageSnapshot: ({size: 6, pages: 1, page: 0, entries: []})
    readonly property int pageSize: pageSnapshot.size
    readonly property int pageCount: pageSnapshot.pages
    property int requestedPage: 0
    readonly property int page: pageSnapshot.page
    readonly property var entries: pageSnapshot.entries
    property bool rowsReady: false
    property bool reconciling: false
    property var pendingReconcile: null
    property int publishingPage: -1
    Timer {
        id: reconcileTimer
        interval: 0
        onTriggered: widget.flushReconcile()
    }
    property var rowRecords: []
    property int nextRowKey: 0
    ListModel { id: appModel }
    function entryFor(key) {
        const record = rowRecords.find(value => value.key === key);
        return record ? record.entry : null;
    }
    function launchEntry(entry, source, newWindow) {
        if (!inputActive || !entry || !entries.includes(entry) || !allEntries.includes(entry)) return false;
        if (source && (!source.visible || !source.enabled || source.modelData !== entry)) return false;
        if (newWindow === true) newWindowRequested(entry);
        else launchRequested(entry, source);
        return true;
    }
    function focusedPin() {
        for (let i = 0; i < apps.count; i++) {
            const button = apps.itemAt(i);
            if (button && button.activeFocus) return button;
        }
        return null;
    }
    function focusPin(id) {
        if (!inputActive) return false;
        for (let i = 0; i < apps.count; i++) {
            const button = apps.itemAt(i);
            if (button && button.modelData && button.modelData.id === id && button.visible && button.enabled) {
                button.forceActiveFocus(Qt.TabFocusReason);
                return true;
            }
        }
        return false;
    }
    function reconcile(explicit, destinationId, pageRequest) {
        if (!rowsReady) return;
        // Model/size changes are level-triggered; a queued explicit request
        // will already read the latest model. Newer navigation wins.
        if (explicit || pendingReconcile === null)
            pendingReconcile = {explicit: explicit, destinationId: destinationId, page: pageRequest};
        if (!reconciling) flushReconcile();
    }
    function flushReconcile() {
        if (reconciling || pendingReconcile === null) return;
        reconcileTimer.stop();
        reconciling = true;
        const request = pendingReconcile;
        pendingReconcile = null;
        try {
            const destinationId = request.destinationId;
            const focused = focusedPin();
            const focusedId = focused && focused.modelData ? focused.modelData.id : "";
            const pagerFocused = pager.activeFocus;
            const emptyFocused = openApps.activeFocus;
            const anchor = destinationId || (!request.explicit ? (focusedId || (entries.length ? entries[0].id : "")) : "");
            const model = allEntries;
            const anchorIndex = anchor ? model.findIndex(entry => entry.id === anchor) : -1;
            const layout = ShortcutsNavigation.pageLayout(model.length, compact ? 4 : 6,
                request.explicit ? request.page : requestedPage, anchorIndex);
            const pageEntries = model.slice(layout.start, layout.end);
            const next = pageEntries.map(entry => rowRecords.find(value => value.entry === entry)
                || {key: String(++nextRowKey), entry: entry});
            const keys = next.map(value => value.key);
            pageSnapshot = {size: layout.size, pages: layout.pages, page: layout.page, entries: pageEntries};
            publishingPage = layout.page;
            requestedPage = layout.page;
            publishingPage = -1;
            rowRecords = next;
            ListSync.syncKeyed(appModel, "entryKey", keys);
            // Deliberate keyboard navigation wins; otherwise restore only
            // focus already owned by this widget. Never steal external focus.
            if (destinationId && focusPin(destinationId)) return;
            if (!inputActive) return;
            if (focusedId && focusPin(focusedId)) return;
            if (focusedId || (pagerFocused && !pager.visible) || (emptyFocused && !openApps.visible)) {
                if (pager.visible && focusedId) pager.forceActiveFocus(Qt.TabFocusReason);
                else if (pageEntries.length) focusPin(pageEntries[0].id);
                else if (openApps.visible) openApps.forceActiveFocus(Qt.TabFocusReason);
            }
        } finally {
            publishingPage = -1;
            reconciling = false;
            // Never reenter ListModel mutation from a synchronous observer.
            // One owned, zero-interval timer drains the newest request.
            if (pendingReconcile !== null) reconcileTimer.start();
        }
    }
    function goToPage(value, destinationId) {
        if (!inputActive) return false;
        reconcile(true, destinationId || "", value);
        return true;
    }
    // Arrow keys, Home and End move between pins, turning the page at its edges.
    function handleNavigationKey(event, entry) {
        if (!inputActive || (event.modifiers !== Qt.NoModifier && event.modifiers !== Qt.KeypadModifier)) return;
        const move = ({[Qt.Key_Left]: "left", [Qt.Key_Right]: "right", [Qt.Key_Up]: "up",
            [Qt.Key_Down]: "down", [Qt.Key_Home]: "home", [Qt.Key_End]: "end",
            [Qt.Key_PageUp]: "page-up", [Qt.Key_PageDown]: "page-down"})[event.key];
        if (!move) return;
        const next = ShortcutsNavigation.target(move, allEntries.indexOf(entry), allEntries.length,
            pageSize, shortcutGrid.columns, mirroredGrid);
        if (next < 0) return;
        event.accepted = true;
        goToPage(Math.floor(next / pageSize), allEntries[next].id);
    }
    onAllEntriesChanged: reconcile(false, "")
    onCompactChanged: reconcile(false, "")
    onRequestedPageChanged: if (requestedPage !== publishingPage) reconcile(true, "", requestedPage)
    Component.onCompleted: {
        rowsReady = true;
        reconcile(false, "");
    }

    GridLayout {
        id: shortcutGrid
        readonly property bool mirroredLayout: LayoutMirroring.enabled !== (layoutDirection === Qt.RightToLeft)
        visible: widget.entries.length > 0
        // Keep the card the same height on short last pages; paging does not
        // reflow the board or move a neighbouring card under the pointer.
        Layout.minimumHeight: widget.pageCount > 1
            ? Math.ceil(widget.capacity / columns) * 48
                + Math.max(0, Math.ceil(widget.capacity / columns) - 1) * rowSpacing : 0
        Layout.fillWidth: true
        columns: Math.max(1, Math.floor((widget.width + columnSpacing) / (48 + columnSpacing)))
        columnSpacing: 8
        rowSpacing: 8

        Repeater {
            id: apps
            model: appModel
            TouchButton {
                id: app
                required property string entryKey
                readonly property var modelData: widget.entryFor(entryKey)
                objectName: "widgetApp-" + (modelData ? modelData.id : "")
                theme: widget.theme
                implicitWidth: 48
                Layout.preferredWidth: 48
                baseHeight: 48
                label: modelData ? modelData.name : ""
                enabled: !!modelData
                property var pressedEntry: null
                property bool pressHeld: false
                property bool pressInvalidated: false
                onPressed: {
                    pressHeld = true;
                    pressedEntry = modelData;
                    pressInvalidated = !widget.inputActive || !pressedEntry;
                }
                onModelDataChanged: if (pressHeld && modelData !== pressedEntry) pressInvalidated = true
                Connections {
                    target: widget
                    function onInputActiveChanged() {
                        if (!widget.inputActive) {
                            if (app.pressHeld) app.pressInvalidated = true;
                            app.settleGlyph();
                        }
                    }
                }
                function clearPress() { pressHeld = false; pressedEntry = null; pressInvalidated = false; }
                onCanceled: clearPress()
                onClicked: {
                    const expected = pressHeld ? pressedEntry : modelData;
                    const accepted = !pressInvalidated && expected === modelData;
                    clearPress();
                    if (accepted) widget.launchEntry(expected, app);
                }
                AppPointerActions {
                    entry: app.modelData
                    pageToken: widget.pageSnapshot
                    enabled: widget.inputActive && app.visible && app.enabled
                    acceptedButtons: Qt.MiddleButton
                    onTriggered: selected => widget.launchEntry(selected, app, true)
                }
                function settleGlyph() { if (glyph) glyph.settle(); }
                Keys.onPressed: event => widget.handleNavigationKey(event, app.modelData)
                contentItem: Item {
                    transform: Translate { x: app.background.contentOffsetX; y: app.background.contentOffset }
                    ShellGlyph {
                        id: glyph
                        anchors.centerIn: parent
                        width: 28
                        height: 28
                        theme: widget.theme
                        monochrome: false
                        source: Artwork.AppIcons.source(app.modelData, "", "application-x-executable")
                        // Hover lifts only the glyph; the 48 px input cell stays put.
                        objectName: "shortcutPinGlyph"
                        readonly property real targetScale: visible && widget.inputActive && motion.spatial
                            && app.enabled && (app.hovered || app.visualFocus) && !app.down ? 1.08 : 1
                        property bool ready: false
                        function settle() {
                            lift.stop();
                            scale = targetScale;
                        }
                        onTargetScaleChanged: if (ready) {
                            lift.stop();
                            if (!visible || !widget.inputActive || !motion.spatial || !motion.duration("settle")) settle();
                            else { lift.to = targetScale; lift.start(); }
                        }
                        onVisibleChanged: if (ready && !visible) settle()
                        Component.onCompleted: { ready = true; settle(); }
                        NumberAnimation {
                            id: lift
                            target: glyph; property: "scale"
                            duration: motion.duration("settle")
                            easing.type: Easing.OutCubic
                        }
                    }
                }
                ToolTip {
                    visible: widget.inputActive && (app.hovered || app.visualFocus)
                    delay: 450
                    text: app.label
                    font.family: widget.theme.fontFamily
                    font.pixelSize: widget.theme.typeScale.caption
                }
            }
        }
        // Empty grid columns otherwise collapse on a short final page.
        // Reserve only the unused app slots, without adding focusable items.
        Repeater {
            // QML can evaluate pageSize before entries has caught up during
            // a compact-mode or pin-count transition. Never create a negative model.
            model: widget.pageCount > 1 ? Math.max(0, widget.pageSize - widget.entries.length) : 0
            Item {
                Layout.minimumWidth: 48
                Layout.preferredWidth: 48
                Layout.minimumHeight: 48
                Layout.preferredHeight: 48
                Accessible.ignored: true
            }
        }
        TouchButton {
            id: pager
            objectName: "widgetShortcutsNextPage"
            visible: widget.pageCount > 1
            theme: widget.theme
            implicitWidth: 48
            Layout.preferredWidth: 48
            Layout.maximumWidth: 48
            Layout.row: Math.floor((widget.capacity - 1) / shortcutGrid.columns)
            Layout.column: (widget.capacity - 1) % shortcutGrid.columns
            baseHeight: 48
            leftPadding: 4
            rightPadding: 4
            plain: true
            text: (widget.page + 1) + "/" + widget.pageCount
            label: "다음 고정 앱 페이지, 현재 " + (widget.page + 1) + "/" + widget.pageCount
            property bool pageHeld: false
            property bool pageInvalidated: false
            property var heldPage: null
            onPressed: {
                pageHeld = true;
                heldPage = widget.pageSnapshot;
                pageInvalidated = !widget.inputActive;
            }
            Connections {
                target: widget
                function onPageSnapshotChanged() {
                    if (pager.pageHeld && pager.heldPage !== widget.pageSnapshot) pager.pageInvalidated = true;
                }
                function onInputActiveChanged() {
                    if (pager.pageHeld && !widget.inputActive) pager.pageInvalidated = true;
                }
            }
            function clearPagePress() { pageHeld = false; pageInvalidated = false; heldPage = null; }
            onCanceled: clearPagePress()
            onClicked: {
                const accepted = !pageInvalidated && (!pageHeld || heldPage === widget.pageSnapshot);
                clearPagePress();
                if (accepted) widget.goToPage((widget.page + 1) % widget.pageCount, "");
            }
            ToolTip.visible: widget.inputActive && (hovered || visualFocus)
            ToolTip.text: label
            ToolTip.delay: 450
        }
    }
    Text {
        id: emptyHint
        objectName: "widgetShortcutsEmptyHint"
        visible: widget.entries.length === 0
        Layout.fillWidth: true
        text: "자주 여는 앱을 고정하면 여기서 바로 열 수 있어요."
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        font.family: widget.theme.fontFamily
        font.variableAxes: widget.theme.fontAxes(Font.Normal)
        font.pixelSize: widget.theme.typeScale.caption
        color: widget.theme.secondary
        // The button below reads this out as its description.
        Accessible.ignored: true
    }
    TouchButton {
        id: openApps
        objectName: "widgetShortcutsOpenApps"
        visible: widget.entries.length === 0
        theme: widget.theme
        Layout.fillWidth: true
        baseHeight: 48
        plain: true
        text: "앱을 고정해 보세요"
        Accessible.description: emptyHint.text
        onClicked: if (widget.inputActive) widget.appsRequested()
    }
}
