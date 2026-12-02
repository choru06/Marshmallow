pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Wayland
import "design.js" as Design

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
    implicitWidth: Math.min(380, shell.targetScreen.width - 16) + 2 * pad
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
                    function onClosed() { shell.notify.dismissPopup(toast.modelData); }
                }
                opacity: 0
                transform: Translate { id: slide; x: toast.moving ? 36 : 0 }
                Component.onCompleted: arrive.start()
                onMovingChanged: {
                    if (!moving) {
                        arrive.stop();
                        slide.x = 0;
                        opacity = 1;
                    }
                }
                ParallelAnimation {
                    id: arrive
                    NumberAnimation { target: toast; property: "opacity"; to: 1; duration: shell.theme.fades ? shell.theme.duration(200) : 0 }
                    NumberAnimation { target: slide; property: "x"; to: 0; duration: toast.moving ? shell.theme.duration(Design.openMs) : 0; easing.type: Easing.OutBack; easing.overshoot: Design.overshoot }
                }
            }
        }
    }
}
