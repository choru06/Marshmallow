// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Wayland
import ".." as Shell
import "../app-icons" as Artwork
import "SwitcherLayout.js" as Layout
import "SwitcherCandyFrame.js" as CandyFrame
import "StandaloneLogic.js" as Standalone

// Alt+Tab / Super+Tab for the standalone session: KWin's tabbox
// org.marshmallow.switcher, driven by StandaloneWindowMonitor's live window
// list instead of KWin's model. The compositor binds a shortcut to
//   qs ipc call marshmallow switcher next|previous|commit|cancel
// and ScreenShell routes it to the output in use.
//
// Holding the modifier and pressing Tab again cycles; releasing Alt/Super,
// Enter or a tap activates; Esc or a tap outside the cards cancels.
Scope {
    id: switcher
    required property var targetScreen
    required property var theme
    // StandaloneWindowMonitor, or null before it exists.
    property var monitor: null
    // ScreenShell performs the activation so its busy/queue rules apply.
    signal activateRequested(string windowId)

    // Snapshot taken when the switcher opens, so cards never reshuffle under
    // the user while they cycle. Most recently used first.
    property var rows: []
    property int currentIndex: -1
    property int presentationRevision: 0
    property bool shown: false
    // Opened from a held shortcut: releasing the modifier commits.
    property bool holdToCommit: false
    readonly property bool ready: !!monitor && monitor.ready === true
    readonly property bool canActivate: ready && monitor.canActivate === true
    readonly property int sessionEpoch: ready && monitor.snapshot ? (monitor.snapshot.sessionEpoch || 0) : 0
    readonly property string message: !monitor ? "창 상태에 연결할 수 없습니다."
        : !ready ? "창 상태를 확인하는 중입니다."
        : !canActivate ? "이 환경에서는 창 전환을 지원하지 않습니다."
        : rows.length === 0 ? "열린 창이 없습니다."
        : !currentRow ? "전환할 창을 선택하세요." : ""
    readonly property var currentRow: currentIndex >= 0 && currentIndex < rows.length ? rows[currentIndex] : null

    // Most-recently-used order of window ids, kept for the whole session.
    property var recentIdentities: []
    readonly property var recent: recentIdentities.map(row => row.id)
    function resetSession() {
        recentIdentities = [];
        if (shown) hide();
        rows = [];
        currentIndex = -1;
    }
    onMonitorChanged: resetSession()
    onReadyChanged: if (!ready) resetSession()
    onSessionEpochChanged: resetSession()
    onCanActivateChanged: if (!canActivate) resetSession()

    function noteActive() {
        if (!monitor || !monitor.ready) return;
        const next = Layout.updateRecent(recentIdentities, monitor.windows || []);
        if (next !== recentIdentities) recentIdentities = next;
    }
    Connections {
        target: switcher.monitor
        function onWindowsChanged() {
            switcher.noteActive();
            // A window that closed while the switcher is open leaves the strip.
            if (switcher.shown) switcher.prune();
        }
    }
    Component.onCompleted: noteActive()

    function orderedRows() {
        if (!canActivate) return [];
        const workspaces = monitor.snapshot && Array.isArray(monitor.snapshot.workspaces)
            ? monitor.snapshot.workspaces : [];
        const labels = Layout.workspaceLabels(workspaces);
        return Layout.orderedWindows(monitor.windows || [], recent)
            .map(row => ({id: row.id, title: String(row.title || row.appId || "창"),
                            appId: String(row.appId || ""), icon: String(row.icon || row.appId || ""),
                            active: row.active === true, output: String(row.output || ""),
                            context: Layout.windowContext(row, labels.get(row.workspaceRef)),
                            geometry: Standalone.validGeometry(row.geometry),
                            revision: presentationRevision}));
    }
    function sameWindow(a, b) {
        return Layout.sameWindow(a, b);
    }
    function liveWindow(row) {
        if (!canActivate || !row) return null;
        return Layout.liveWindow(monitor.windows || [], row);
    }
    function prune() {
        const selected = currentRow;
        // Freeze ordering and metadata, but remove vanished/replaced targets.
        const keep = Layout.pruneWindows(rows, canActivate ? (monitor.windows || []) : []);
        if (keep.length === rows.length) return;
        rows = keep;
        // Never silently choose a different window on modifier release.
        // Another Tab, arrow key or explicit card selection chooses again.
        currentIndex = keep.findIndex(row => sameWindow(row, selected));
        if (keep.length === 0 && shown) emptyClose.restart();
    }

    // First press: the strip appears with the previous window chosen (the one
    // a quick Alt+Tab returns to). Later presses move the choice along.
    function open(reverse, hold) {
        noteActive();
        presentationRevision = presentationRevision >= 2147483646 ? 1 : presentationRevision + 1;
        rows = orderedRows();
        holdToCommit = hold !== false;
        const count = rows.length;
        currentIndex = count === 0 ? -1 : reverse ? count - 1
            : count > 1 && rows[0].active ? 1 : 0;
        // Latch before showing; even a same-turn shortcut cancellation
        // must not destroy the view before the exit transition.
        panelLoader.active = true;
        shown = true;
        emptyClose.restart();
        return count > 0 ? "opened" : "empty";
    }
    function cycle(reverse) {
        if (!shown) return open(reverse, true);
        step(reverse ? -1 : 1);
        return "moved";
    }
    function step(delta) {
        const count = rows.length;
        if (count === 0) return;
        currentIndex = currentIndex < 0 ? (delta < 0 ? count - 1 : 0)
            : (currentIndex + delta + count) % count;
    }
    function select(index) {
        if (index >= 0 && index < rows.length) currentIndex = index;
    }
    function selectRow(row) {
        // A retiring delegate may still receive a queued tap. Match its
        // actual target, not the index that a different card now occupies.
        if (!shown || !row || row.revision !== presentationRevision || !liveWindow(row)) return false;
        const index = rows.findIndex(item => sameWindow(item, row));
        if (index < 0) return false;
        select(index);
        return true;
    }
    function commit() {
        if (!shown) return "closed";
        const selected = currentRow;
        const live = liveWindow(selected);
        hide();
        if (!selected) return "empty";
        if (!live) return "cancelled";
        // Active state belongs to the live snapshot, not the frozen card.
        if (live.active !== true) activateRequested(selected.id);
        return "activated";
    }
    function cancel() {
        if (!shown) return "closed";
        hide();
        return "cancelled";
    }
    function hide() {
        shown = false;
        holdToCommit = false;
        emptyClose.stop();
    }
    // An empty strip explains itself briefly, then gets out of the way.
    Timer {
        id: emptyClose
        interval: 1400
        onTriggered: if (switcher.shown && switcher.rows.length === 0) switcher.hide()
    }

    // The same "sheet" recipe as every Marshmallow sheet (and, through the
    // shell's motion mirror, KWin's Alt+Tab): speed, curves, entry scale and
    // rise, fades, reduced motion and "animations off" all come from it.
    Shell.MotionStyle { id: motion; theme: switcher.theme; channel: "sheet" }
    // 0 closed .. 1 open; the veil follows it.
    readonly property real reveal: Math.max(0, Math.min(1, revealPose.reveal))

    PanelWindow {
        id: window
        screen: switcher.targetScreen
        anchors { left: true; right: true; top: true; bottom: true }
        visible: switcher.shown || revealPose.running
        color: "transparent"
        exclusionMode: ExclusionMode.Ignore
        // Input only while it is meant to be used; a closing strip passes taps through.
        mask: Region {
            width: switcher.shown ? window.width : 0
            height: switcher.shown ? window.height : 0
        }
        WlrLayershell.namespace: "dock"
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.keyboardFocus: switcher.shown ? WlrKeyboardFocus.Exclusive : WlrKeyboardFocus.None

        // Keep the transition and MRU state ready from login, but do not
        // create the whole panel, ListView and its controls until first use.
        Shell.MotionTransition {
            id: revealPose
            objectName: "nativeSwitcherMotion"
            style: motion
            shown: switcher.shown
            animateOnCompleted: false
        }
        Loader {
            id: panelLoader
            objectName: "nativeSwitcherPanelLoader"
            anchors.fill: parent
            focus: true
            active: false
            onLoaded: if (switcher.shown) item.focusSelection()
            sourceComponent: FocusScope {
                id: surface
                objectName: "nativeSwitcher"
                focus: true
                function focusSelection() {
                    forceActiveFocus();
                    strip.queueReveal();
                }
                Connections {
                    target: switcher
                    function onShownChanged() {
                        if (switcher.shown) surface.focusSelection();
                    }
                }
                Keys.onPressed: event => {
                    switch (event.key) {
                    case Qt.Key_Tab: switcher.step(event.modifiers & Qt.ShiftModifier ? -1 : 1); break;
                    case Qt.Key_Backtab: switcher.step(-1); break;
                    case Qt.Key_Right: switcher.step(strip.effectiveLayoutDirection === Qt.RightToLeft ? -1 : 1); break;
                    case Qt.Key_Left: switcher.step(strip.effectiveLayoutDirection === Qt.RightToLeft ? 1 : -1); break;
                    case Qt.Key_Down: switcher.step(1); break;
                    case Qt.Key_Up: switcher.step(-1); break;
                    case Qt.Key_PageDown: strip.page(1); break;
                    case Qt.Key_PageUp: strip.page(-1); break;
                    case Qt.Key_Home: switcher.select(0); break;
                    case Qt.Key_End: switcher.select(switcher.rows.length - 1); break;
                    case Qt.Key_Return: case Qt.Key_Enter: case Qt.Key_Select: case Qt.Key_Space:
                        if (!event.isAutoRepeat) switcher.commit();
                        break;
                    case Qt.Key_Escape:
                        if (!event.isAutoRepeat) switcher.cancel();
                        break;
                    default: return;
                    }
                    event.accepted = true;
                }
                Keys.onReleased: event => {
                    if (!switcher.holdToCommit || event.isAutoRepeat) return;
                    if ([Qt.Key_Alt, Qt.Key_Meta, Qt.Key_Super_L, Qt.Key_Super_R, Qt.Key_AltGr].includes(event.key)) {
                        event.accepted = true;
                        switcher.commit();
                    }
                }

                // A quiet veil; a tap on it cancels.
                Rectangle {
                    anchors.fill: parent
                    color: switcher.theme.ink
                    opacity: 0.14 * switcher.reveal
                    TapHandler { onTapped: switcher.cancel() }
                }

                Shell.MaterialSurface {
                    id: panel
                    objectName: "nativeSwitcherPanel"
                    theme: switcher.theme
                    surfaceRole: "panel"
                    readonly property var metrics: Layout.metrics(window.width, window.height,
                        switcher.theme.typeScale.body, switcher.theme.typeScale.control, switcher.rows.length,
                        switcher.theme.typeScale.caption, switcher.rows.some(row => row.context !== ""))
                    readonly property real pad: metrics.pad
                    readonly property real cardWidth: metrics.cardWidth
                    readonly property real cardHeight: metrics.cardHeight
                    readonly property real gap: metrics.gap
                    readonly property bool stacked: metrics.stacked
                    // Resolve the same desktop entry as the icon, only for
                    // visible delegates. Never present a guessed app name.
                    function detail(row) {
                        const id = (row.appId || row.icon).replace(/\.desktop$/, "");
                        const entry = id && (Artwork.AppIcons.exactEntries[id] || Artwork.AppIcons.entries[id.toLowerCase()]);
                        const name = entry && entry.name;
                        if (!name) return row.context;
                        const title = row.title.trim().toLowerCase();
                        const app = name.toLowerCase();
                        // A title like "Skate" does not identify the app Kate.
                        if (title === app || (title.endsWith(app)
                                && /[\s–—|·-]/.test(title[title.length - app.length - 1]))) return row.context;
                        return row.context ? name + " · " + row.context : name;
                    }
                    width: metrics.panelWidth
                    height: metrics.panelHeight
                    anchors.centerIn: parent
                    radius: Math.min(28, switcher.theme.radius + 8)
                    // Pose and fade straight from the shared transition.
                    scale: motion.spatial ? revealPose.poseScale : 1
                    transform: Translate {
                        x: motion.spatial ? revealPose.poseX : 0
                        y: motion.spatial ? revealPose.poseY : 0
                    }
                    opacity: revealPose.fadeAmount
                    // Taps on the panel itself are not taps on the veil.
                    TapHandler {}

                    // Keep the document name and its suffix readable even
                    // when the workspace and connector names are long.
                    Text {
                        objectName: "nativeSwitcherSelectedTitle"
                        visible: header.visible && !!switcher.currentRow
                        x: panel.pad + 4
                        y: panel.pad
                        width: Math.max(0, header.x - x - 8)
                        height: header.height
                        clip: true
                        verticalAlignment: Text.AlignVCenter
                        text: switcher.currentRow ? switcher.currentRow.title : ""
                        textFormat: Text.PlainText
                        elide: Text.ElideMiddle
                        color: switcher.theme.ink
                        font.family: switcher.theme.fontFamily
                        font.variableAxes: switcher.theme.fontAxes(Font.Bold)
                        font.weight: Font.Bold
                        font.pixelSize: switcher.theme.typeScale.body + 1
                        Accessible.ignored: true
                    }
                    Text {
                        id: header
                        objectName: "nativeSwitcherHeader"
                        visible: switcher.rows.length > 0 && height > 0
                        readonly property real available: Math.max(0, panel.width - 2 * panel.pad - 8)
                        readonly property string detail: !panel.stacked && switcher.currentRow
                            ? panel.detail(switcher.currentRow) : ""
                        x: panel.pad + 4 + available - width
                        y: panel.pad
                        width: switcher.currentRow ? Math.min(Math.ceil(implicitWidth), available / 2) : available
                        height: panel.metrics.headerHeight
                        clip: true
                        verticalAlignment: Text.AlignVCenter
                        text: switcher.currentRow
                            ? (switcher.currentIndex + 1) + "/" + switcher.rows.length
                                + (detail ? " · " + detail : "")
                            : switcher.message
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        color: switcher.theme.secondary
                        font.family: switcher.theme.fontFamily
                        font.variableAxes: switcher.theme.fontAxes(Font.Normal)
                        font.pixelSize: switcher.theme.typeScale.caption
                        Accessible.ignored: !!switcher.currentRow
                        Accessible.role: Accessible.StaticText
                        Accessible.name: text
                    }
                    Text {
                        id: note
                        objectName: "nativeSwitcherMessage"
                        visible: switcher.rows.length === 0
                        anchors.centerIn: parent
                        width: Math.max(0, panel.width - 2 * panel.pad)
                        height: Math.min(implicitHeight, Math.max(0, panel.height - 2 * panel.pad))
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                        wrapMode: Text.Wrap
                        elide: Text.ElideRight
                        maximumLineCount: 2
                        clip: true
                        text: switcher.message
                        textFormat: Text.PlainText
                        color: switcher.theme.secondary
                        font.family: switcher.theme.fontFamily
                        font.pixelSize: switcher.theme.typeScale.control
                        Accessible.role: Accessible.StaticText
                        Accessible.name: text
                    }

                    // A quiet position cue in the existing header gap. It
                    // describes the frozen MRU selection, not scroll position.
                    // It disappears if the header or selection is unavailable.
                    Rectangle {
                        id: positionRail
                        objectName: "nativeSwitcherPositionRail"
                        x: panel.pad
                        y: panel.pad + header.height + (panel.metrics.headerGap - height) / 2
                        width: Math.max(0, panel.width - 2 * panel.pad)
                        height: 3
                        radius: height / 2
                        color: switcher.theme.tint
                        readonly property var marker: Layout.selectionMarker(width, switcher.rows.length,
                            switcher.currentIndex, strip.effectiveLayoutDirection === Qt.RightToLeft)
                        visible: header.visible && panel.metrics.headerGap >= height
                            && strip.interactive && marker.width > 0
                        enabled: false
                        Accessible.ignored: true
                        Rectangle {
                            objectName: "nativeSwitcherPositionMarker"
                            x: positionRail.marker.x
                            width: positionRail.marker.width
                            height: parent.height
                            radius: height / 2
                            color: switcher.theme.berry
                        }
                    }

                    ListView {
                        id: strip
                        objectName: "nativeSwitcherStrip"
                        visible: switcher.rows.length > 0
                        x: panel.pad
                        y: panel.pad + header.height + panel.metrics.headerGap
                        width: Math.max(0, panel.width - 2 * panel.pad)
                        height: panel.metrics.stripHeight
                        orientation: panel.stacked ? ListView.Vertical : ListView.Horizontal
                        spacing: panel.gap
                        clip: true
                        interactive: panel.stacked ? contentHeight > height : contentWidth > width
                        boundsBehavior: Flickable.StopAtBounds
                        // Retain the ListView and focus scope across opens, but
                        // release the icons and press surfaces after the exit.
                        model: switcher.shown || !revealPose.restingClosed ? switcher.rows : null
                        currentIndex: switcher.currentIndex
                        highlightFollowsCurrentItem: false
                        keyNavigationEnabled: false
                        Accessible.role: Accessible.List
                        Accessible.name: "열린 창"
                        function page(direction) {
                            if (!count) return;
                            const span = panel.stacked ? height : width;
                            const size = panel.stacked ? panel.cardHeight : panel.cardWidth;
                            const step = Math.max(1, Math.floor((span + spacing) / (size + spacing)));
                            if (switcher.currentIndex < 0) switcher.step(direction);
                            else switcher.select(Math.max(0, Math.min(count - 1, switcher.currentIndex + direction * step)));
                        }
                        // Defer until the model and viewport have both settled. The
                        // same callback is coalesced across selection/geometry changes.
                        function queueReveal() { Qt.callLater(strip.revealSelection); }
                        function revealSelection() {
                            const index = switcher.currentIndex;
                            if (!switcher.shown || index < 0 || index >= count || width <= 0) return;
                            cancelFlick();
                            forceLayout();
                            positionViewAtIndex(index, ListView.Contain);
                        }
                        onCurrentIndexChanged: queueReveal()
                        onWidthChanged: queueReveal()
                        onHeightChanged: queueReveal()
                        onOrientationChanged: queueReveal()
                        onCountChanged: queueReveal()
                        delegate: Item {
                            id: card
                            required property var modelData
                            required property int index
                            readonly property bool selected: index === switcher.currentIndex
                            readonly property string detail: panel.detail(modelData)
                            width: panel.cardWidth
                            height: panel.cardHeight
                            objectName: "nativeSwitcherCard-" + index
                            Accessible.role: Accessible.ListItem
                            Accessible.name: modelData.title + (modelData.active ? ", 지금 보는 창" : "")
                                + (detail ? ", " + detail : "")
                                + ", " + (index + 1) + "/" + switcher.rows.length
                            Accessible.selected: selected
                            Accessible.description: modelData.geometry
                                ? "창 크기 " + Math.round(modelData.geometry.width) + " × " + Math.round(modelData.geometry.height) + " 논리 픽셀" : ""
                            Accessible.onPressAction: if (switcher.selectRow(card.modelData)) switcher.commit()

                            // The selection itself is immediate; only the
                            // decorative body relaxes inside its fixed hit slot.
                            // Never grow into an adjacent card or clipped edge.
                            property bool snappingLift: false
                            readonly property bool elasticSelection: motion.spatial && switcher.shown
                                && switcher.theme.highContrast !== true
                            readonly property real targetLift: selected && elasticSelection ? 1 : 0
                            property real lift: targetLift
                            readonly property real paintScale: elasticSelection
                                ? 0.96 + 0.04 * Math.max(0, Math.min(1, lift)) : 1
                            function snapLift() {
                                snappingLift = true;
                                lift = Qt.binding(() => targetLift);
                                snappingLift = false;
                            }
                            onElasticSelectionChanged: snapLift()
                            Connections {
                                target: motion
                                function onSignatureChanged() { card.snapLift(); }
                            }
                            Behavior on lift {
                                enabled: card.elasticSelection && !card.snappingLift
                                NumberAnimation {
                                    duration: motion.duration("press")
                                    easing.type: motion.easing("settle")
                                    easing.bezierCurve: motion.bezierCurve("settle")
                                }
                            }
                            Shell.PressSurface {
                                id: face
                                anchors.fill: parent
                                theme: switcher.theme
                                pressed: tap.pressed
                                hovered: hover.hovered
                                selected: card.selected
                                // This scope owns a single selection ring;
                                // PressSurface's outer keyboard ring would clip.
                                keyboardFocus: false
                                baseColor: panel.stacked && !switcher.theme.highContrast ? "transparent" : switcher.theme.card
                                curve: panel.stacked ? 16 : 20
                                scale: card.paintScale
                            }
                            Rectangle {
                                id: selectionRing
                                objectName: "nativeSwitcherSelectionRing"
                                anchors.fill: parent
                                anchors.margins: 2
                                radius: Math.max(0, face.radius - 2)
                                color: "transparent"
                                border.width: switcher.theme.highContrast ? 3 : 2
                                border.color: switcher.theme.berry
                                visible: card.selected
                                enabled: false
                                Accessible.ignored: true
                                antialiasing: true
                            }
                            Item {
                                id: content
                                objectName: "nativeSwitcherCardContent"
                                anchors.centerIn: parent
                                anchors.verticalCenterOffset: panel.metrics.badgeBand / 2
                                width: Math.max(0, parent.width - 2 * panel.metrics.cardInset)
                                height: panel.stacked ? parent.height - 2 * panel.metrics.cardInset
                                    : windowSlot.height + panel.metrics.iconGap + title.height
                                        + panel.metrics.contextGap + panel.metrics.contextHeight
                                readonly property real textInset: panel.stacked ? windowSlot.width + 8 : 0
                                scale: face.scale
                                Item {
                                    id: windowSlot
                                    objectName: "nativeSwitcherWindowSlot"
                                    width: panel.stacked ? height : parent.width
                                    height: panel.stacked ? panel.metrics.leadingIconSize : panel.metrics.iconSize
                                    y: panel.stacked ? (parent.height - height) / 2 : 0
                                    visible: height > 0
                                    readonly property var framePose: CandyFrame.pose(width, height, card.modelData.geometry)
                                    readonly property bool shaded: framePose !== null
                                        && switcher.theme.highContrast !== true
                                        && (switcher.theme.effectiveGraphicsQuality || switcher.theme.graphicsQuality) !== "simple"
                                    // A single schematic from frozen observed geometry. No
                                    // screenshot capture, synthetic document contents or input.
                                    Rectangle {
                                        visible: windowSlot.shaded
                                        x: windowFrame.x
                                        y: windowFrame.y + 3
                                        width: windowFrame.width
                                        height: windowFrame.height
                                        radius: windowFrame.radius
                                        color: switcher.theme.isDark ? switcher.theme.paper : switcher.theme.ink
                                        opacity: card.selected ? 0.17 : 0.09
                                        Accessible.ignored: true
                                    }
                                    Rectangle {
                                        id: windowFrame
                                        objectName: "nativeSwitcherCandyFrame"
                                        visible: windowSlot.framePose !== null
                                        width: visible ? windowSlot.framePose.width : 0
                                        height: visible ? windowSlot.framePose.height : 0
                                        x: (windowSlot.width - width) / 2
                                        y: (windowSlot.height - height - 3) / 2
                                        radius: Math.min(9, width / 4, height / 4)
                                        color: switcher.theme.paper
                                        border.width: card.selected ? 2 : 1
                                        border.color: card.selected || switcher.theme.highContrast
                                            ? switcher.theme.berry : switcher.theme.secondary
                                        antialiasing: true
                                        Accessible.ignored: true
                                        Rectangle {
                                            anchors.horizontalCenter: parent.horizontalCenter
                                            y: 4
                                            width: Math.min(18, parent.width / 3)
                                            height: 2
                                            radius: 1
                                            color: card.selected ? switcher.theme.berry : switcher.theme.secondary
                                            Accessible.ignored: true
                                        }
                                    }
                                    Image {
                                        objectName: "nativeSwitcherCandyIcon"
                                        x: (windowSlot.width - width) / 2
                                        y: windowFrame.visible ? windowFrame.y + (windowFrame.height - height) / 2 + 2
                                            : (windowSlot.height - height) / 2
                                        source: windowSlot.height > 0
                                            ? Artwork.AppIcons.windowSource({icon: card.modelData.icon, appId: card.modelData.appId}) : ""
                                        sourceSize: Qt.size(128, 128)
                                        width: windowSlot.framePose !== null ? windowSlot.framePose.icon : windowSlot.height
                                        height: width
                                        fillMode: Image.PreserveAspectFit
                                        asynchronous: true
                                        smooth: true
                                        Accessible.ignored: true
                                    }
                                }
                                Text {
                                    id: title
                                    objectName: "nativeSwitcherCardTitle"
                                    x: content.textInset
                                    y: panel.stacked ? (parent.height - height - context.height) / 2
                                        : windowSlot.height + panel.metrics.iconGap
                                    width: parent.width - x
                                    height: panel.metrics.titleHeight
                                    clip: true
                                    horizontalAlignment: panel.stacked ? Text.AlignLeft : Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    text: Layout.cardTitle(card.modelData.title,
                                        card.modelData.active, panel.metrics.showBadge,
                                        !panel.metrics.contextHeight && !panel.metrics.headerHeight
                                            ? card.detail : "")
                                    textFormat: Text.PlainText
                                    wrapMode: panel.stacked ? Text.NoWrap : Text.Wrap
                                    maximumLineCount: panel.metrics.titleLines
                                    elide: panel.stacked ? Text.ElideMiddle : Text.ElideRight
                                    color: switcher.theme.ink
                                    font.family: switcher.theme.fontFamily
                                    font.variableAxes: switcher.theme.fontAxes(card.selected ? Font.Bold : Font.Normal)
                                    font.weight: card.selected ? Font.Bold : Font.Normal
                                    font.pixelSize: switcher.theme.typeScale.control
                                }
                                Text {
                                    id: context
                                    objectName: "nativeSwitcherCardContext"
                                    visible: height > 0
                                    x: content.textInset
                                    y: title.y + title.height + panel.metrics.contextGap
                                    width: title.width
                                    height: card.detail ? panel.metrics.contextHeight : 0
                                    clip: true
                                    horizontalAlignment: title.horizontalAlignment
                                    verticalAlignment: Text.AlignVCenter
                                    text: card.detail
                                    textFormat: Text.PlainText
                                    elide: Text.ElideMiddle
                                    color: switcher.theme.secondary
                                    font.family: switcher.theme.fontFamily
                                    font.variableAxes: switcher.theme.fontAxes(Font.Normal)
                                    font.pixelSize: switcher.theme.typeScale.caption
                                    Accessible.ignored: true
                                }
                            }
                            // The window already in front.
                            Rectangle {
                                objectName: "nativeSwitcherActive"
                                visible: card.modelData.active && panel.metrics.showBadge
                                anchors.top: parent.top
                                anchors.right: parent.right
                                anchors.margins: 10
                                width: badge.implicitWidth + 14
                                height: panel.metrics.badgeHeight
                                radius: height / 2
                                color: switcher.theme.berry
                                scale: face.scale
                                Text {
                                    id: badge
                                    anchors.centerIn: parent
                                    text: "지금"
                                    textFormat: Text.PlainText
                                    color: switcher.theme.paper
                                    font.family: switcher.theme.fontFamily
                                    font.variableAxes: switcher.theme.fontAxes(Font.Bold)
                                    font.weight: Font.Bold
                                    font.pixelSize: switcher.theme.typeScale.caption
                                }
                            }
                            HoverHandler { id: hover }
                            property var pressIntent: null
                            TapHandler {
                                id: tap
                                onPressedChanged: {
                                    if (pressed) card.pressIntent = Layout.cardPressIntent(card.modelData,
                                        switcher.rows, switcher.presentationRevision);
                                }
                                onCanceled: card.pressIntent = null
                                onTapped: {
                                    const intent = card.pressIntent;
                                    card.pressIntent = null;
                                    if (Layout.cardPressMatches(intent, card.modelData, switcher.rows,
                                            switcher.presentationRevision) && switcher.selectRow(card.modelData))
                                        switcher.commit();
                                }
                            }
                            // ListView can reassign modelData while a passive
                            // grab is held. Even an A→B→A reassignment cancels.
                            onModelDataChanged: card.pressIntent = null
                        }
                    }
                }
            }
        }
    }
}
