import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs as NativeDialogs
import Marshmallow.Kit 1.0

Dialog {
    id: panel
    required property var theme
    required property var backup
    signal restored()
    objectName: "planningBackupDialog"
    title: qsTr("백업 및 복구")
    modal: true
    focus: true
    anchors.centerIn: parent
    width: Math.min(480, parent.width - 20)
    padding: 12
    closePolicy: backup.busy ? Popup.NoAutoClose : Popup.CloseOnEscape
    background: Rectangle { color: panel.theme.window; radius: panel.theme.radius; border.color: panel.theme.tint }
    onOpened: { backup.reset(); closeButton.forceActiveFocus() }
    onClosed: if (!backup.busy) backup.reset()

    Connections {
        target: panel.backup
        function onRestored() { panel.restored() }
    }
    NativeDialogs.FileDialog {
        id: saveDialog
        title: qsTr("새 백업 파일 저장")
        fileMode: NativeDialogs.FileDialog.SaveFile
        defaultSuffix: "jsonl"
        nameFilters: [qsTr("Marshmallow 백업 (*.jsonl)")]
        onAccepted: panel.backup.exportFile(selectedFile)
    }
    NativeDialogs.FileDialog {
        id: openDialog
        title: qsTr("복원할 백업 선택")
        fileMode: NativeDialogs.FileDialog.OpenFile
        nameFilters: [qsTr("Marshmallow 백업 (*.jsonl)")]
        onAccepted: panel.backup.inspectFile(selectedFile)
    }
    contentItem: ColumnLayout {
        spacing: 8
        MallowLabel {
            theme: panel.theme
            Layout.fillWidth: true
            text: qsTr("저장된 모든 항목을 백업합니다. 백업은 암호화되지 않은 평문입니다.")
            wrapMode: Text.Wrap
        }
        RowLayout {
            Layout.fillWidth: true
            MallowButton {
                theme: panel.theme
                text: qsTr("백업 저장…")
                Layout.fillWidth: true
                Layout.preferredWidth: 48
                enabled: panel.backup.available && !panel.backup.busy
                onClicked: saveDialog.open()
            }
            MallowButton {
                theme: panel.theme
                text: qsTr("백업 검사…")
                Layout.fillWidth: true
                Layout.preferredWidth: 48
                enabled: panel.backup.available && !panel.backup.busy
                onClicked: openDialog.open()
            }
        }
        MallowLabel {
            theme: panel.theme
            Layout.fillWidth: true
            visible: panel.backup.preview.count !== undefined
            textFormat: Text.PlainText
            wrapMode: Text.WrapAnywhere
            text: visible ? qsTr("%1 · %2개 항목\n기존 ID는 그대로 두고 없는 항목만 추가합니다.").arg(panel.backup.preview.name).arg(panel.backup.preview.count) : ""
        }
        MallowButton {
            objectName: "planningRestoreInspected"
            theme: panel.theme
            Layout.fillWidth: true
            visible: panel.backup.preview.count !== undefined
            enabled: visible && !panel.backup.busy
            text: qsTr("검사한 백업 복원")
            onClicked: panel.backup.restoreInspected()
        }
        BusyIndicator {
            Layout.alignment: Qt.AlignHCenter
            running: panel.backup.busy && !panel.theme.reducedMotion
            visible: running
        }
        MallowLabel {
            objectName: "planningBackupStatus"
            theme: panel.theme
            Layout.fillWidth: true
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            text: panel.backup.status
            Accessible.role: Accessible.AlertMessage
        }
        RowLayout {
            Layout.fillWidth: true
            MallowButton {
                theme: panel.theme
                Layout.fillWidth: true
                text: qsTr("작업 취소")
                visible: panel.backup.busy
                onClicked: panel.backup.cancel()
            }
            MallowButton {
                id: closeButton
                objectName: "planningBackupClose"
                theme: panel.theme
                Layout.fillWidth: true
                text: qsTr("닫기")
                enabled: !panel.backup.busy
                onClicked: panel.close()
            }
        }
    }
}
