pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Wayland
import "design.js" as Design
import "NotificationPolicy.js" as Policy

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
                // Popups leave on their own. The notification stays in the list.
                Timer {
                    interval: Policy.popupDuration(toast.note.expireTimeout)
                    running: !toast.critical && interval > 0 && !toast.hovered && !swipe.active
                    onTriggered: shell.notify.dismissPopup(toast.modelData)
                }
                Connections {
                    target: toast.modelData
                    // The service emits closed before removing the model entry.
                    // Clean up only; asking it to expire again would re-enter close().
                    function onClosed() { shell.notify.forgetPopup(toast.modelData); }
                }
                // Push a popup sideways to put it away. It stays in the list.
                DragHandler {
                    id: swipe
                    target: toast
                    yAxis.enabled: false
                    onActiveChanged: {
                        if (active) return;
                        if (Math.abs(toast.x) > 110) shell.notify.dismissPopup(toast.modelData);
                        else toast.x = 0;
                    }
                }
                Behavior on x {
                    enabled: shell.theme.motionEnabled && shell.theme.travel > 0 && !swipe.active
                    NumberAnimation { duration: shell.theme.duration(220); easing.type: Easing.OutBack }
                }
                readonly property bool moving: shell.theme.motionEnabled && shell.theme.travel > 0
                opacity: 0
                transform: Translate { id: slide; x: toast.moving ? 36 : 0 }
                Component.onCompleted: arrive.start()
                ParallelAnimation {
                    id: arrive
                    NumberAnimation { target: toast; property: "opacity"; to: 1; duration: shell.theme.fades ? shell.theme.duration(200) : 0 }
                    NumberAnimation { target: slide; property: "x"; to: 0; duration: shell.theme.duration(Design.openMs); easing.type: Easing.OutBack; easing.overshoot: Design.overshoot }
                }
            }
        }
    }
}
