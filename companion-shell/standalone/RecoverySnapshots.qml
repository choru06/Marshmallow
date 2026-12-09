import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Same fixed emergency palette and dimensions as RecoveryWindow.
ColumnLayout {
    id: panel
    required property var host
    spacing: 12
    property bool expanded: false
    onExpandedChanged: if (!expanded) {
        if (confirm) confirm.checked = false;
        if (chooser && chooser.popup) chooser.popup.close();
    }

    Connections {
        target: panel.host
        function onSnapshotChanged() { confirm.checked = false }
        function onSnapshotListChanged() { if (chooser && chooser.popup) chooser.popup.close() }
    }

    Button {
        objectName: "openSnapshots"
        Layout.fillWidth: true
        Layout.minimumHeight: 48
        text: panel.expanded ? qsTr("설정 스냅샷 접기") : qsTr("설정 스냅샷")
        enabled: !panel.host.snapshotBusy
        onClicked: panel.expanded = !panel.expanded
    }

    ColumnLayout {
        visible: panel.expanded
        Layout.fillWidth: true
        spacing: 12

        Label {
            Layout.fillWidth: true
            font.bold: true
            text: qsTr("설정 보관 및 선택 복원")
            Accessible.role: Accessible.Heading
        }
        Label {
            Layout.fillWidth: true
            text: qsTr("모든 셸을 닫은 뒤 사용하세요. 보관 파일에는 개인 메모 등도 포함될 수 있습니다. 공유하지 마세요.")
            wrapMode: Text.Wrap
        }
        Button {
            objectName: "createSnapshot"
            Layout.fillWidth: true
            Layout.minimumHeight: 48
            text: qsTr("현재 설정 보관")
            enabled: panel.host.canEditSnapshots
            onClicked: panel.host.createSnapshot()
        }
        Button {
            objectName: "refreshSnapshots"
            Layout.fillWidth: true
            Layout.minimumHeight: 48
            text: qsTr("스냅샷 목록 불러오기")
            enabled: !panel.host.busy
            onClicked: panel.host.refreshSnapshots()
        }
        Label {
            objectName: "snapshotMessage"
            Layout.fillWidth: true
            text: panel.host.snapshotMessage
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
        }
        ComboBox {
            id: chooser
            objectName: "snapshotChooser"
            Layout.fillWidth: true
            Layout.minimumHeight: 48
            model: panel.host.snapshotLabels
            currentIndex: panel.host.snapshotIndex
            // The controller owns selection. Avoid indexing a QVariantList
            // across the Python/QML boundary while the model is replaced.
            displayText: panel.host.snapshotSelectionLabel || qsTr("복원할 시점 선택")
            enabled: panel.expanded && !panel.host.busy && count > 0
            Accessible.name: qsTr("복원할 스냅샷")
            onActivated: function(index) {
                if (enabled && index >= 0 && index < count) panel.host.selectSnapshot(index)
            }
        }
        Label {
            Layout.fillWidth: true
            text: qsTr("복원할 설정 그룹")
            font.bold: true
        }
        Repeater {
            model: [
                { bit: 1, title: qsTr("외형 설정"), name: "snapshotAppearance" },
                { bit: 2, title: qsTr("접근성 설정"), name: "snapshotAccessibility" },
                { bit: 4, title: qsTr("그래픽 설정"), name: "snapshotGraphics" }
            ]
            delegate: CheckBox {
                required property var modelData
                objectName: modelData.name
                Layout.fillWidth: true
                Layout.minimumHeight: 48
                text: modelData.title
                checked: (panel.host.snapshotMask & modelData.bit) !== 0
                enabled: !panel.host.busy && panel.host.snapshotIndex >= 0
                onToggled: panel.host.setSnapshotGroup(modelData.bit, checked)
            }
        }
        Button {
            objectName: "previewSnapshot"
            Layout.fillWidth: true
            Layout.minimumHeight: 48
            text: qsTr("복원 미리보기")
            enabled: panel.host.canPreviewSnapshot
            onClicked: panel.host.previewSnapshot()
        }
        Label {
            objectName: "snapshotPreview"
            Layout.fillWidth: true
            text: panel.host.snapshotPreview
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
        }
        Label {
            Layout.fillWidth: true
            text: qsTr("선택하지 않은 설정과 메모·할 일·잠금·전원 정책은 유지합니다. 적용 전 현재 설정을 별도 보관합니다.")
            wrapMode: Text.Wrap
        }
        CheckBox {
            id: confirm
            objectName: "confirmSnapshot"
            Layout.fillWidth: true
            Layout.minimumHeight: 48
            text: qsTr("미리보기 내용을 확인했습니다")
            enabled: panel.host.canApplySnapshot
        }
        Button {
            objectName: "restoreSnapshot"
            Layout.fillWidth: true
            Layout.minimumHeight: 48
            text: qsTr("선택한 설정 복원")
            enabled: panel.expanded && panel.host.canApplySnapshot && confirm.checked
            onClicked: panel.host.restoreSnapshot(confirm.checked)
        }
    }
}
