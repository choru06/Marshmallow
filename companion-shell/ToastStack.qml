pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import Quickshell
import Quickshell.Wayland

// Notification popups, stacked under the status chip on the first screen.
PanelWindow {
    id: toasts
    required property var shell
    readonly property var notes: shell.firstScreen && shell.notify ? shell.notify.popups : []
    readonly property int pad: 22
    readonly property int edgeMargin: 2
    readonly property real availableWidth: Math.max(1, shell.targetScreen.width - 2 * edgeMargin)
    readonly property real availableHeight: Math.max(1, shell.targetScreen.height - margins.top - edgeMargin)
    readonly property real inputTop: Math.min(viewport.height, Math.max(0, toastColumn.y - viewport.contentY))
    readonly property real inputBottom: Math.max(0, Math.min(viewport.height, toastColumn.y + toastColumn.implicitHeight - viewport.contentY))
    screen: shell.targetScreen
    // Popups also show over a fullscreen app. Do not disturb is the way to silence them.
    visible: notes.length > 0
    anchors.top: true
    anchors.right: true
    margins.top: Math.min(56, Math.max(edgeMargin, shell.targetScreen.height - 48 - 2 * pad - edgeMargin))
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
    WlrLayershell.namespace: "marshmallow-toasts"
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
                model: toasts.notes
                ToastCard {
                    id: toast
                    required property var modelData
                    readonly property real viewportY: toastColumn.y + y - viewport.contentY
                    width: toastColumn.width
                    theme: shell.theme
                    center: shell.notify
                    note: modelData
                    floating: true
                    // Reading time begins only when the whole card can be read.
                    // Taller cards remain until an explicit action, and scrolling
                    // gives every newly revealed card a fresh reading window.
                    expiryPaused: !toasts.visible || viewport.Window.visibility === Window.Hidden
                        || viewport.Window.visibility === Window.Minimized || viewport.moving
                        || viewportY < -0.5 || viewportY + height > viewport.height + 0.5
                    onCloseRequested: modelData.dismiss()
                    onActivated: shell.notify.dismissPopup(modelData)
                    // A swipe or timeout only hides the popup; its history entry remains.
                    onSwiped: shell.notify.dismissPopup(modelData)
                    onExpired: shell.notify.dismissPopup(modelData)
                    Connections {
                        target: toast.modelData
                        // The service emits closed before removing the model entry.
                        // Clean up only; asking it to expire again would re-enter close().
                        function onClosed() { shell.notify.forgetPopup(toast.modelData); }
                    }
                }
            }
        }
    }
}
