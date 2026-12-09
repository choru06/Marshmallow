pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import Quickshell
import Quickshell.Wayland
import "NotificationPolicy.js" as Policy
import "ListSync.js" as ListSync
import "ToastGeometry.js" as Geometry

// Notification popups, stacked under the status chip of the output in use:
// the one with the active window (ScreenShell.toastOutput), else the first one.
PanelWindow {
    id: toasts
    required property var shell
    readonly property bool hostsPopups: typeof shell.toastOutput === "boolean" ? shell.toastOutput : shell.firstScreen === true
    readonly property var notes: hostsPopups && shell.notify ? shell.notify.popups : []
    // Like the tray collection, key the delegates by live object identity.
    // A recycled service ID must not inherit a previous object's dismissal,
    // gesture or expiry timer. In-place replacements keep their own card.
    property double nextCardKey: 0
    readonly property var noteByKey: Object.create(null)
    function noteFor(key) { return noteByKey[key] || null; }
    // Snapshot the original visible cards once, before any delegate layout changes.
    // If a later event removes the first anchor, use a surviving original
    // candidate, never the intermediate (possibly unpolished) geometry.
    property var readingCandidates: null
    function cardRows() {
        const rows = [];
        for (let i = 0; i < popupCards.count; ++i) {
            const card = popupCards.itemAt(i);
            if (card) rows.push({key: card.noteKey, y: toastColumn.y + card.y, height: card.height});
        }
        return rows;
    }
    function syncCards() {
        const keys = [];
        const seen = new Set();
        const previous = new Map(Object.keys(noteByKey).map(key => [noteByKey[key], key]));
        for (const note of notes) {
            if (!Policy.noteKey(note) || seen.has(note)) continue;
            seen.add(note);
            const key = previous.get(note) || String(++nextCardKey);
            noteByKey[key] = note;
            keys.push(key);
        }
        const liveKeys = new Set(keys);
        // Model changes may arrive in a burst before Column has polished.
        // Carry the original candidate offsets through the entire burst.
        if (viewport && popupCards) {
            // A return to the top overrides even an unconsumed burst anchor.
            // Otherwise keep the first snapshot through intermediate layouts.
            readingCandidates = Geometry.carryReadingCandidates(readingCandidates,
                readingCandidates === null ? cardRows() : [], viewport.contentY,
                viewport.height, viewport.originY, viewport.moving);
        }
        // Keep the old lookup alive until the old delegates are removed.
        ListSync.syncKeyed(cards, "noteKey", keys);
        for (const key of Object.keys(noteByKey)) if (!liveKeys.has(key)) delete noteByKey[key];
        if (scrollSettle) scrollSettle.restart();
    }
    function dismissLivePopup(note) {
        if (note && notes.includes(note)) shell.notify.dismissPopup(note);
    }
    onNotesChanged: syncCards()
    Component.onCompleted: syncCards()
    ListModel { id: cards }
    readonly property var budget: Geometry.windowBudget(availableWidth, shell.targetScreen.height,
        Math.max(Number(shell.islandRowBottom) || 0, Number(shell.islandBottom) || 0), edgeMargin)
    readonly property int pad: budget.pad
    readonly property int edgeMargin: 2
    readonly property int horizontalEdge: Geometry.outputEdge(shell.targetScreen.width,edgeMargin,true)
    readonly property real availableWidth: Math.max(1, shell.targetScreen.width - 2 * horizontalEdge)
    readonly property real availableHeight: budget.height
    // A growing stack moves older cards down before the native window has
    // followed. Judge them against the height being granted, so an arrival
    // does not pause and restart their reading time.
    readonly property real readableHeight: Math.max(viewport.height, implicitHeight)
    readonly property real inputTop: Math.min(viewport.height, Math.max(0, toastColumn.y - viewport.contentY))
    readonly property real inputBottom: Math.max(0, Math.min(viewport.height, toastColumn.y + toastColumn.implicitHeight - viewport.contentY))
    screen: shell.targetScreen
    // Popups also show over a fullscreen app. Do not disturb is the way to silence them.
    visible: notes.length > 0
    anchors.top: true
    anchors.right: true
    // Under the status chip, and below the island's own row on a narrow output,
    // folded or open, so a new popup is never hidden behind it.
    margins.top: budget.top
    margins.right: horizontalEdge
    // Shadow space belongs to the native window's budget, not outside it.
    implicitWidth: Math.min(380 + 2 * pad, availableWidth)
    implicitHeight: Math.min(toastColumn.implicitHeight + 2 * pad, availableHeight)
    color: "transparent"
    // Keep the shadow click-through and clip input to the visible part of the
    // column. A scrolled card must never claim input beyond this native window.
    mask: Region {
        x: toasts.pad
        y: Math.floor(toasts.inputTop)
        width: Math.max(0, Math.floor(toasts.width - 2 * toasts.pad))
        height: Math.max(0, Math.min(Math.floor(toasts.height), Math.ceil(toasts.inputBottom)) - y)
    }
    exclusionMode: ExclusionMode.Ignore
    WlrLayershell.namespace: "notification"
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
    WlrLayershell.layer: WlrLayer.Overlay
    // Owned coalescer: no deferred callback into a removed output.
    // Only cancel actual out-of-bounds scrolling or a reading-anchor correction.
    function clampScroll() {
        if (!visible) { readingCandidates = null; return; }
        // Column may not yet have polished the last model mutation.
        // Read final geometry only after its positioner has run.
        toastColumn.forceLayout();
        const preserve = readingCandidates && !viewport.moving && viewport.contentY > viewport.originY + 0.5;
        const rows = preserve ? cardRows() : [];
        const anchor = preserve
            ? Geometry.survivingAnchor(readingCandidates, new Set(rows.map(row => row.key))) : null;
        readingCandidates = null;
        const next = Geometry.anchoredPosition(anchor, rows,
            viewport.contentY, viewport.originY, viewport.contentHeight, viewport.height);
        if (Math.abs(viewport.contentY - next) > 0.5) {
            viewport.cancelFlick();
            viewport.contentY = next;
        }
    }
    Timer { id: scrollSettle; interval: 0; onTriggered: toasts.clampScroll() }
    onVisibleChanged: if (!visible) { readingCandidates = null; scrollSettle.stop(); }
    Flickable {
        id: viewport
        objectName: "notificationPopupViewport"
        anchors.fill: parent
        contentWidth: width
        contentHeight: toastColumn.implicitHeight + 2 * toasts.pad
        clip: true
        interactive: contentHeight > height
        boundsBehavior: Flickable.StopAtBounds
        flickableDirection: Flickable.VerticalFlick
        onWidthChanged: scrollSettle.restart()
        onHeightChanged: scrollSettle.restart()
        onContentHeightChanged: scrollSettle.restart()
        onMovementStarted: toasts.readingCandidates = null
        ScrollIndicator.vertical: ScrollIndicator {}
        Column {
            id: toastColumn
            objectName: "notificationPopupColumn"
            x: toasts.pad
            y: toasts.pad
            width: Math.max(1, viewport.width - 2 * toasts.pad)
            spacing: 10
            Repeater {
                id: popupCards
                objectName: "notificationPopupCards"
                model: cards
                ToastCard {
                    id: toast
                    required property string noteKey
                    readonly property real viewportY: toastColumn.y + y - viewport.contentY
                    width: toastColumn.width
                    theme: shell.theme
                    center: shell.notify
                    note: toasts.noteFor(noteKey)
                    floating: true
                    // Reading time begins only when the whole card can be read.
                    // Taller cards remain until an explicit action, and scrolling
                    // gives every newly revealed card a fresh reading window.
                    readonly property bool clipped: viewportY < -0.5 || viewportY + height > toasts.readableHeight + 0.5
                    // Judged once the column has finished placing every card: in the
                    // middle of a relayout a card can look clipped for a moment.
                    property bool shownWhole: false
                    onClippedChanged: layoutSettle.restart()
                    Component.onCompleted: layoutSettle.restart()
                    Timer { id: layoutSettle; interval: 0; onTriggered: toast.shownWhole = !toast.clipped }
                    expiryPaused: !toasts.visible || viewport.Window.visibility === Window.Hidden
                        || viewport.Window.visibility === Window.Minimized || viewport.moving || !shownWhole
                    onCloseRequested: toasts.dismissLivePopup(toast.note)
                    onActivated: toasts.dismissLivePopup(toast.note)
                    // A swipe or timeout only hides the popup; its history entry remains.
                    onSwiped: toasts.dismissLivePopup(toast.note)
                    onExpired: toasts.dismissLivePopup(toast.note)
                    Connections {
                        target: toast.note
                        // The service emits closed before removing the model entry.
                        // Clean up only; asking it to expire again would re-enter close().
                        function onClosed() { shell.notify.forgetPopup(toast.note); }
                    }
                }
            }
        }
    }
}
