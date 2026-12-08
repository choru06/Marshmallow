import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowConfirmDialog {
    id: dialog
    required property string fieldName
    required property string fieldLabel
    property bool dateAccepted: true
    property alias dateText: field.text
    readonly property bool canConfirm: presentationRequested && dateAccepted && !field.inputMethodComposing

    closePolicy: presentationRequested && !field.inputMethodComposing
                 ? Popup.CloseOnEscape : Popup.NoAutoClose
    onOpened: field.forceActiveFocus()

    contentItem: ColumnLayout {
        MallowLabel {
            theme: dialog.theme
            Layout.fillWidth: true
            text: dialog.message
            wrapMode: Text.Wrap
        }
        MallowField {
            id: field
            objectName: dialog.fieldName
            theme: dialog.theme
            Layout.fillWidth: true
            maximumLength: 10
            Accessible.name: dialog.fieldLabel
            onAccepted: if (dialog.canConfirm) dialog.accept()
        }
    }
    footer: Item {
        enabled: dialog.presentationRequested
        implicitHeight: actions.implicitHeight + 24
        GridLayout {
            id: actions
            anchors.fill: parent
            anchors.margins: 12
            columnSpacing: 8
            rowSpacing: 8
            columns: width >= cancel.implicitWidth + confirm.implicitWidth + columnSpacing ? 2 : 1
            MallowButton {
                id: cancel
                objectName: "cancelButton"
                theme: dialog.theme
                text: dialog.cancelText
                Layout.fillWidth: true
                onClicked: dialog.reject()
            }
            MallowButton {
                id: confirm
                objectName: "confirmButton"
                theme: dialog.theme
                text: dialog.confirmationText
                primary: true
                enabled: dialog.canConfirm
                Layout.fillWidth: true
                onClicked: dialog.accept()
            }
        }
    }
}
