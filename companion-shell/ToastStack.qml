pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import Quickshell
import Quickshell.Wayland
import "NotificationPolicy.js" as Policy
import "ListSync.js" as ListSync

// Notification popups, stacked under the status chip of the output in use:
// the one with the active window (ScreenShell.toastOutput), else the first one.
PanelWindow {
    id: toasts
    required property var shell
    readonly property bool hostsPopups: typeof shell.toastOutput === "boolean" ? shell.toastOutput : shell.firstScreen === true
    readonly property var notes: hostsPopups && shell.notify ? shell.notify.popups : []
    // Cards are keyed by notification. A new popup or a dismissal only adds or
    // removes its own card, so the others keep their entrance, swipe and reading time.
    readonly property var noteByKey: ({})
    function noteFor(key) { return noteByKey[key] || null; }
    function syncCards() {
        const keys = [];
        for (const note of notes) {
            const key = Policy.noteKey(note);
            if (!key || keys.includes(key)) continue;
            noteByKey[key] = note;
            keys.push(key);
        }
        ListSync.syncKeyed(cards, "noteKey", keys);
        for (const key of Object.keys(noteByKey)) if (!keys.includes(key)) delete noteByKey[key];
    }
    onNotesChanged: syncCards()
    Component.onCompleted: syncCards()
    ListModel { id: cards }
    readonly property int pad: 22
    readonly property int edgeMargin: 2
    readonly property real availableWidth: Math.max(1, shell.targetScreen.width - 2 * edgeMargin)
    readonly property real availableHeight: Math.max(1, shell.targetScreen.height - margins.top - edgeMargin)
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
    readonly property real topClearance: Math.max(56, Math.ceil(Math.max(Number(shell.islandRowBottom) || 0,
                                                                         Number(shell.islandBottom) || 0)) - pad)
    margins.top: Math.min(topClearance, Math.max(edgeMargin, shell.targetScreen.height - 48 - 2 * pad - edgeMargin))
    margins.right: edgeMargin
    // Shadow space belongs to the native window's budget, not outside it.
    implicitWidth: Math.max(2 * pad + 1, Math.min(380 + 2 * pad, availableWidth))
    implicitHeight: Math.min(toastColumn.implicitHeight + 2 * pad, availableHeight)
    color: "transparent"
    // Keep the shadow click-through and clip input to the visible part of the
    // column. A scrolled card must never claim input beyond this native window.
    mask: Region {
        x: toasts.pad
        y: Math.floor(toasts.inputTop)
        width: toastColumn.width
        height: Math.max(0, Math.ceil(toasts.inputBottom) - y)
    }
    exclusionMode: ExclusionMode.Ignore
    WlrLayershell.namespace: "notification"
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
    WlrLayershell.layer: WlrLayer.Overlay
    function clampScroll() {
        viewport.cancelFlick();
        viewport.contentY = Math.max(0, Math.min(viewport.contentY, Math.max(0, viewport.contentHeight - viewport.height)));
    }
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
        onWidthChanged: Qt.callLater(toasts.clampScroll)
        onHeightChanged: Qt.callLater(toasts.clampScroll)
        onContentHeightChanged: Qt.callLater(toasts.clampScroll)
        ScrollIndicator.vertical: ScrollIndicator {}
        Column {
            id: toastColumn
            objectName: "notificationPopupColumn"
            x: toasts.pad
            y: toasts.pad
            width: Math.max(1, viewport.width - 2 * toasts.pad)
            spacing: 10
            Repeater {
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
                    onCloseRequested: shell.notify.dismissPopup(toast.note)
                    onActivated: shell.notify.dismissPopup(toast.note)
                    // A swipe or timeout only hides the popup; its history entry remains.
                    onSwiped: shell.notify.dismissPopup(toast.note)
                    onExpired: shell.notify.dismissPopup(toast.note)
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
