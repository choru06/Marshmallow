pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Wayland

// Notification popups, stacked under the status chip on the first screen.
PanelWindow {
    id: toasts
    required property var shell
    readonly property var notes: shell.firstScreen && shell.notify ? shell.notify.popups : []
    readonly property int pad: 22
    screen: shell.targetScreen
    // Popups also show over a fullscreen app. Do not disturb is the way to silence them.
    visible: notes.length > 0
    anchors.top: true
    anchors.right: true
    margins.top: 56
    margins.right: 2
    implicitWidth: Math.max(2 * pad + 1, Math.min(380 + 2 * pad, shell.targetScreen.width - 4))
    implicitHeight: toastColumn.implicitHeight + 2 * pad
    color: "transparent"
    mask: Region { item: toastColumn }
    exclusionMode: ExclusionMode.Ignore
    WlrLayershell.namespace: "marshmallow-toasts"
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
    WlrLayershell.layer: WlrLayer.Overlay
    Column {
        id: toastColumn
        x: toasts.pad
        y: toasts.pad
        width: parent.width - 2 * toasts.pad
        spacing: 10
        Repeater {
            model: toasts.notes
            ToastCard {
                id: toast
                required property var modelData
                width: toastColumn.width
                theme: shell.theme
                center: shell.notify
                note: modelData
                floating: true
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
