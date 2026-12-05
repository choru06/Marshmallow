import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Dialog {
    id: control
    required property var theme
    property string message
    property string confirmationText: qsTr("확인")
    property string cancelText: qsTr("취소")
    modal: true
    focus: true
    closePolicy: Popup.CloseOnEscape
    padding: 16
    standardButtons: Dialog.NoButton
    background: Rectangle {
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
    footer: Item {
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
                objectName: "confirmButton"
                theme: control.theme
                text: control.confirmationText
                primary: true
                Layout.fillWidth: true
                onClicked: control.accept()
            }
        }
    }
    // Safe default: focus cancellation, not the action that changes data.
    onOpened: cancelButton.forceActiveFocus()
}
