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
                // Popups leave on their own. The notification stays in the list.
                Timer {
                    interval: toast.note.expireTimeout > 0 ? Math.max(2000, toast.note.expireTimeout * 1000) : 5000
                    running: !toast.critical
                    onTriggered: shell.notify.dismissPopup(toast.modelData)
                }
                Connections {
                    target: toast.modelData
                    function onClosed() { shell.notify.dismissPopup(toast.modelData); }
                }
                // Push a popup sideways to put it away. It stays in the list.
                DragHandler {
                    target: toast
                    yAxis.enabled: false
                    onActiveChanged: {
                        if (active) return;
                        if (Math.abs(toast.x) > 110) shell.notify.dismissPopup(toast.modelData);
                        else toast.x = 0;
                    }
                }
                Behavior on x {
                    enabled: shell.theme.motionEnabled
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
