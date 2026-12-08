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
    property var recent: []
    function resetSession() {
        recent = [];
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
        const list = monitor.windows || [];
        const live = new Set(list.map(row => String(row.id)));
        let next = recent.filter(id => live.has(id));
        const active = list.find(row => row.active === true);
        if (active) next = [String(active.id)].concat(next.filter(id => id !== String(active.id)));
        if (next.length !== recent.length || next.some((id, i) => id !== recent[i])) recent = next;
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
        const list = (monitor.windows || []).filter(row => row && row.id !== undefined && row.id !== null && row.id !== "");
        const ranks = new Map();
        for (let i = 0; i < recent.length; ++i)
            if (!ranks.has(recent[i])) ranks.set(recent[i], i);
        const rank = id => ranks.has(String(id)) ? ranks.get(String(id)) : recent.length;
        const workspaces = monitor.snapshot && Array.isArray(monitor.snapshot.workspaces)
            ? monitor.snapshot.workspaces : [];
        return list.map((row, index) => ({row: row, index: index}))
            .sort((a, b) => rank(a.row.id) - rank(b.row.id) || a.index - b.index)
            .map(entry => ({id: String(entry.row.id), title: String(entry.row.title || entry.row.appId || "창"),
                            appId: String(entry.row.appId || ""), icon: String(entry.row.icon || entry.row.appId || ""),
                            active: entry.row.active === true, output: String(entry.row.output || ""),
                            context: Layout.windowContext(entry.row, Standalone.workspaceLabel(entry.row, workspaces)),
                            geometry: Standalone.validGeometry(entry.row.geometry),
                            revision: presentationRevision}));
    }
    function sameWindow(a, b) {
        return !!a && !!b && String(a.id) === String(b.id)
            && String(a.appId || "") === String(b.appId || "");
    }
    function liveWindow(row) {
        if (!canActivate || !row) return null;
        return (monitor.windows || []).find(item => sameWindow(item, row)) || null;
    }
    function prune() {
        const selected = currentRow;
        // Freeze ordering and metadata, but remove vanished/replaced targets.
        const byId = new Map();
        if (canActivate) {
            for (const item of monitor.windows || []) {
                if (!item) continue;
                const id = String(item.id);
                if (!byId.has(id)) byId.set(id, new Set());
                byId.get(id).add(String(item.appId || ""));
            }
        }
        const keep = rows.filter(row => {
            const apps = byId.get(String(row.id));
            return !!apps && apps.has(String(row.appId || ""));
        });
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
                    case Qt.Key_Home: switcher.select(0); break;
                    case Qt.Key_End: switcher.select(switcher.rows.length - 1); break;
                    case Qt.Key_Return: case Qt.Key_Enter: case Qt.Key_Space: switcher.commit(); break;
                    case Qt.Key_Escape: switcher.cancel(); break;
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

                    Text {
                        id: header
                        objectName: "nativeSwitcherHeader"
                        visible: switcher.rows.length > 0 && height > 0
                        x: panel.pad + 4
                        y: panel.pad
                        width: Math.max(0, panel.width - 2 * panel.pad - 8)
                        height: panel.metrics.headerHeight
                        clip: true
                        verticalAlignment: Text.AlignVCenter
                        text: switcher.currentRow
                            ? (switcher.currentIndex + 1) + "/" + switcher.rows.length + " · "
                                + (switcher.currentRow.context ? switcher.currentRow.context + " · " : "")
                                + switcher.currentRow.title
                            : switcher.message
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        color: switcher.theme.ink
                        font.family: switcher.theme.fontFamily
                        font.variableAxes: switcher.theme.fontAxes(Font.Bold)
                        font.weight: Font.Bold
                        font.pixelSize: switcher.theme.typeScale.body + 1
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
                            && strip.contentWidth > strip.width && marker.width > 0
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
                        height: panel.cardHeight
                        orientation: ListView.Horizontal
                        spacing: panel.gap
                        clip: true
                        interactive: contentWidth > width
                        boundsBehavior: Flickable.StopAtBounds
                        model: switcher.rows
                        currentIndex: switcher.currentIndex
                        highlightFollowsCurrentItem: false
                        keyNavigationEnabled: false
                        Accessible.role: Accessible.List
                        Accessible.name: "열린 창"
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
                        onCountChanged: queueReveal()
                        delegate: Item {
                            id: card
                            required property var modelData
                            required property int index
                            readonly property bool selected: index === switcher.currentIndex
                            width: panel.cardWidth
                            height: panel.cardHeight
                            objectName: "nativeSwitcherCard-" + index
                            Accessible.role: Accessible.ListItem
                            Accessible.name: modelData.title + (modelData.active ? ", 지금 보는 창" : "")
                                + (modelData.context ? ", " + modelData.context : "")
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
                                curve: 20
                                scale: card.paintScale
                            }
                            Rectangle {
                                id: selectionRing
                                objectName: "nativeSwitcherSelectionRing"
                                anchors.fill: parent
                                anchors.margins: 2
                                radius: Math.max(0, Math.min(18, width / 2, height / 2))
                                color: "transparent"
                                border.width: switcher.theme.highContrast ? 3 : 2
                                border.color: switcher.theme.berry
                                visible: card.selected
                                enabled: false
                                Accessible.ignored: true
                                antialiasing: true
                            }
                            Column {
                                objectName: "nativeSwitcherCardContent"
                                anchors.centerIn: parent
                                anchors.verticalCenterOffset: panel.metrics.badgeBand / 2
                                width: Math.max(0, parent.width - 2 * panel.metrics.cardInset)
                                spacing: 0
                                scale: face.scale
                                Item {
                                    id: windowSlot
                                    objectName: "nativeSwitcherWindowSlot"
                                    width: parent.width
                                    height: panel.metrics.iconSize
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
                                Item {
                                    width: 1
                                    height: panel.metrics.iconGap
                                    visible: height > 0
                                }
                                Text {
                                    objectName: "nativeSwitcherCardTitle"
                                    width: parent.width
                                    height: Math.min(implicitHeight, panel.metrics.titleHeight)
                                    clip: true
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    text: Layout.cardTitle(
                                        !panel.metrics.contextHeight && !panel.metrics.headerHeight && card.modelData.context
                                            ? card.modelData.context + " · " + card.modelData.title : card.modelData.title,
                                        card.modelData.active, panel.metrics.showBadge)
                                    textFormat: Text.PlainText
                                    wrapMode: Text.Wrap
                                    maximumLineCount: panel.metrics.titleLines
                                    elide: Text.ElideRight
                                    color: switcher.theme.ink
                                    font.family: switcher.theme.fontFamily
                                    font.variableAxes: switcher.theme.fontAxes(card.selected ? Font.Bold : Font.Normal)
                                    font.pixelSize: switcher.theme.typeScale.control
                                }
                                Item {
                                    width: 1
                                    height: panel.metrics.contextGap
                                    visible: height > 0 && !!card.modelData.context
                                }
                                Text {
                                    objectName: "nativeSwitcherCardContext"
                                    visible: panel.metrics.contextHeight > 0 && !!card.modelData.context
                                    width: parent.width
                                    height: panel.metrics.contextHeight
                                    clip: true
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    text: card.modelData.context
                                    textFormat: Text.PlainText
                                    elide: Text.ElideRight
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
                            TapHandler {
                                id: tap
                                onTapped: if (switcher.selectRow(card.modelData)) switcher.commit()
                            }
                        }
                    }
                }
            }
        }
    }
}
