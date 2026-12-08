import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Dialog {
    id: control
    required property var theme
    property string message
    property string confirmationText: qsTr("확인")
    property string cancelText: qsTr("취소")
    // Action sheets can share the same modal motion with only a close button.
    property bool confirmationVisible: true
    property bool confirmationEnabled: true
    property bool inputComposing: false
    property Item initialFocusItem: null
    readonly property bool canConfirm: presentationRequested && confirmationVisible && confirmationEnabled && !inputComposing
    function confirmIfReady() {
        if (canConfirm) accept()
    }
    // Qt owns modal lifetime, escape/accept/reject and focus restoration.
    // The shared controller owns the painted pose. No deferred data action.
    property bool presentationRequested: false
    readonly property bool presentationRunning: dialogMotion.running
    readonly property real presentationScale: dialogMotion.scale
    readonly property real presentationY: dialogMotion.y
    MallowPageMotion {
        id: dialogMotion
        theme: control.theme
        active: control.presentationRequested
        // Reduced motion uses immediate native popup lifecycle (0ms).
        allowReducedFade: false
    }
    x: parent ? Math.round((parent.width - width) / 2) + dialogMotion.x : 0
    y: parent ? Math.round((parent.height - height) / 2) + dialogMotion.y : 0
    scale: dialogMotion.scale
    opacity: presentationRequested || dialogMotion.running ? dialogMotion.opacity : 0
    transformOrigin: Popup.Center
    onAboutToShow: presentationRequested = true
    onAboutToHide: presentationRequested = false
    // Keep the actual popup alive while the common controller paints the
    // transition; Qt retains modal input ownership until the exit finishes.
    enter: Transition {
        PauseAnimation { duration: Math.max(dialogMotion.enterMs, dialogMotion.plannedDuration) }
    }
    exit: Transition {
        PauseAnimation { duration: Math.max(dialogMotion.exitMs, dialogMotion.plannedDuration) }
    }
    modal: true
    focus: true
    closePolicy: presentationRequested && !inputComposing ? Popup.CloseOnEscape : Popup.NoAutoClose
    padding: 16
    standardButtons: Dialog.NoButton
    background: MallowMaterialSurface {
        theme: control.theme
        material: control.theme.panelMaterial || "milk"
        effectOpacity: control.theme.panelFxOpacity || 0
        backdrop: ApplicationWindow.window ? ApplicationWindow.window.background : null
        allowLocalBlur: true
        color: control.theme.window
        radius: Math.min(control.theme.radius, width / 2, height / 2)
        border.width: 1
        border.color: control.theme.tint
    }
    header: MallowLabel {
        theme: control.theme
        text: control.title
        heading: true
        padding: 16
    }
    contentItem: ColumnLayout {
        MallowLabel {
            Layout.fillWidth: true
            theme: control.theme
            text: control.message
            wrapMode: Text.Wrap
        }
    }
    Binding {
        target: control.contentItem
        property: "enabled"
        value: control.presentationRequested
        when: control.contentItem !== null
    }
    footer: Item {
        enabled: control.presentationRequested
        implicitHeight: actions.implicitHeight + 24
        RowLayout {
            id: actions
            anchors.fill: parent
            anchors.margins: 12
            spacing: 8
            MallowButton {
                id: cancelButton
                objectName: "cancelButton"
                theme: control.theme
                text: control.cancelText
                Layout.fillWidth: true
                onClicked: control.reject()
            }
            MallowButton {
                objectName: control.confirmationVisible ? "confirmButton" : ""
                visible: control.confirmationVisible
                enabled: control.canConfirm
                theme: control.theme
                text: control.confirmationText
                primary: true
                Layout.fillWidth: true
                onClicked: control.confirmIfReady()
            }
        }
    }
    // Safe default: focus cancellation, not the action that changes data.
    onOpened: (initialFocusItem || cancelButton).forceActiveFocus()
    onVisibleChanged: if (visible && presentationRequested && !initialFocusItem) cancelButton.forceActiveFocus()
}
