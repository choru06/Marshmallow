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
    objectName: "widgetShortcuts"
    signal launchRequested(var entry, Item source)
    signal appsRequested()

    readonly property var allEntries: {
        const apps = [];
        for (const id of theme.pinnedApps || []) {
            if (typeof id !== "string") continue;
            const entry = Artwork.AppIcons.exactEntries[id] || Artwork.AppIcons.entries[id.toLowerCase()];
            if (entry && !apps.some(app => app.id === entry.id)) apps.push(entry);
        }
        return apps;
    }
    readonly property int capacity: compact ? 4 : 6
    readonly property int pageSize: allEntries.length > capacity ? capacity - 1 : capacity
    readonly property int pageCount: Math.max(1, Math.ceil(allEntries.length / pageSize))
    property int requestedPage: 0
    readonly property int page: Math.max(0, Math.min(requestedPage, pageCount - 1))
    readonly property var entries: allEntries.slice(page * pageSize, (page + 1) * pageSize)
    property bool rowsReady: false
    property var rowRecords: []
    property int nextRowKey: 0
    ListModel { id: appModel }
    function entryFor(key) {
        const record = rowRecords.find(value => value.key === key);
        return record ? record.entry : null;
    }
    function launchEntry(entry, source) {
        if (!visible || !enabled || !entry || !entries.includes(entry)) return false;
        if (source && (!source.visible || !source.enabled || source.modelData !== entry)) return false;
        launchRequested(entry, source);
        return true;
    }
    function syncEntries() {
        const next = entries.map(entry => rowRecords.find(value => value.entry === entry)
            || {key: String(++nextRowKey), entry: entry});
        const keys = next.map(value => value.key);
        let removedFocus = false;
        for (let i = 0; i < apps.count; i++) {
            const button = apps.itemAt(i);
            if (button && button.activeFocus && !keys.includes(button.entryKey)) removedFocus = true;
        }
        rowRecords = next;
        ListSync.syncKeyed(appModel, "entryKey", keys);
        if (removedFocus) {
            if (pager.visible) pager.forceActiveFocus(Qt.TabFocusReason);
            else if (apps.count && apps.itemAt(0)) apps.itemAt(0).forceActiveFocus(Qt.TabFocusReason);
            else if (openApps.visible) openApps.forceActiveFocus(Qt.TabFocusReason);
        }
    }
    // Arrow keys, Home and End move between pins, turning the page at its edges.
    function handleNavigationKey(event, entry) {
        if (!visible || !enabled || (event.modifiers !== Qt.NoModifier && event.modifiers !== Qt.KeypadModifier)) return;
        const move = ({[Qt.Key_Left]: "left", [Qt.Key_Right]: "right", [Qt.Key_Up]: "up",
            [Qt.Key_Down]: "down", [Qt.Key_Home]: "home", [Qt.Key_End]: "end",
            [Qt.Key_PageUp]: "page-up", [Qt.Key_PageDown]: "page-down"})[event.key];
        if (!move) return;
        const next = ShortcutsNavigation.target(move, allEntries.indexOf(entry), allEntries.length,
            pageSize, shortcutGrid.columns, mirroredGrid);
        if (next < 0) return;
        event.accepted = true;
        requestedPage = Math.floor(next / pageSize);
        for (let i = 0; i < apps.count; i++) {
            const button = apps.itemAt(i);
            if (button && button.modelData === allEntries[next]) button.forceActiveFocus(Qt.TabFocusReason);
        }
    }
    onEntriesChanged: if (rowsReady) syncEntries()
    onPageCountChanged: requestedPage = Math.max(0, Math.min(requestedPage, pageCount - 1))
    Component.onCompleted: {
        rowsReady = true;
        syncEntries();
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
                onClicked: widget.launchEntry(modelData, app)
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
                        readonly property real targetScale: visible && widget.visible && motion.spatial
                            && app.enabled && (app.hovered || app.visualFocus) && !app.down ? 1.08 : 1
                        property bool ready: false
                        function settle() {
                            lift.stop();
                            scale = targetScale;
                        }
                        onTargetScaleChanged: if (ready) {
                            lift.stop();
                            if (!visible || !widget.visible || !motion.spatial || !motion.duration("settle")) settle();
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
                    visible: app.hovered || app.visualFocus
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
            onClicked: widget.requestedPage = (widget.page + 1) % widget.pageCount
            ToolTip.visible: hovered || visualFocus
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
        onClicked: widget.appsRequested()
    }
}
