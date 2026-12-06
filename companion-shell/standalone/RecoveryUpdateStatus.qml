import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Fixed recovery theme is inherited from RecoveryWindow, no user settings.
ColumnLayout {
    id: panel
    required property var host
    property bool allowRefresh: true
    property bool expanded: false
    spacing: 12

    Button {
        objectName: "openUpdateRecovery"
        Layout.fillWidth: true
        Layout.minimumHeight: 48
        text: panel.expanded ? qsTr("업데이트 복구 접기") : qsTr("업데이트 복구")
        onClicked: panel.expanded = !panel.expanded
    }

    ColumnLayout {
        visible: panel.expanded
        Layout.fillWidth: true
        spacing: 12

        Label {
            Layout.fillWidth: true
            text: qsTr("설치 및 업데이트 진단")
            font.bold: true
            Accessible.role: Accessible.Heading
        }
        Label {
            Layout.fillWidth: true
            text: qsTr("중단된 작업과 이전 설치본의 상태를 확인합니다. 이 화면에서는 설치 파일을 변경하지 않습니다.")
            wrapMode: Text.Wrap
        }
        Button {
            objectName: "refreshUpdateRecovery"
            Layout.fillWidth: true
            Layout.minimumHeight: 48
            text: panel.host.busy ? qsTr("확인 중…") : qsTr("업데이트 상태 조회")
            enabled: panel.allowRefresh && !panel.host.busy
            onClicked: panel.host.refresh()
        }
        Label {
            objectName: "updateRecoveryMessage"
            Layout.fillWidth: true
            text: panel.host.message
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
        }
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: statusLabel.implicitHeight + 24
            visible: panel.host.summary.length > 0
            radius: 16
            color: "#FFF8F8"
            Label {
                id: statusLabel
                objectName: "updateRecoverySummary"
                anchors.fill: parent
                anchors.margins: 12
                text: panel.host.summary
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
            }
        }
        Label {
            Layout.fillWidth: true
            visible: panel.host.advice.length > 0
            text: panel.host.advice
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
        }
        Label {
            Layout.fillWidth: true
            visible: panel.host.command.length > 0
            text: qsTr("외부 배포 폴더에서 실행할 미리보기 명령")
            font.bold: true
            wrapMode: Text.Wrap
        }
        TextArea {
            objectName: "updateRecoveryCommand"
            Layout.fillWidth: true
            Layout.minimumHeight: 48
            visible: panel.host.command.length > 0
            readOnly: true
            selectByMouse: true
            text: panel.host.command
            textFormat: TextEdit.PlainText
            wrapMode: TextEdit.Wrap
            Accessible.name: qsTr("복구 미리보기 명령")
        }
        Label {
            Layout.fillWidth: true
            visible: panel.host.command.length > 0
            text: qsTr("설치 당시와 동일한 XDG 경로를 사용하고 모든 셸·복구 창·네이티브 앱을 닫은 후 적용하세요. 롤백은 미리보기 토큰이 필요합니다.")
            wrapMode: Text.Wrap
        }
    }
}
