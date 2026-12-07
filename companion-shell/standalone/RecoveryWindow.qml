import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Emergency-only fixed Strawberry seed from source/palettes.json and design.json.
// Do not import theme, settings, shaders, Quickshell or shared shell components.
ApplicationWindow {
    id: root
    required property var host
    title: qsTr("마시멜로 복구")
    width: 520
    height: 650
    minimumWidth: 320
    minimumHeight: 360
    visible: true
    color: "#FAEDF0"
    palette.window: "#FAEDF0"
    palette.windowText: "#493239"
    palette.base: "#FFF8F8"
    palette.text: "#493239"
    palette.button: "#FFF0F0"
    palette.buttonText: "#493239"
    palette.highlight: "#934358"
    palette.highlightedText: "#FFFFFF"
    font.pixelSize: 16
    onClosing: function(event) {
        if (root.host.snapshotBusy)
            event.accepted = false
    }

    Connections {
        target: root.host
        function onChanged() { confirmation.checked = false }
    }

    ScrollView {
        id: scroll
        anchors.fill: parent
        anchors.margins: 16
        contentWidth: availableWidth
        clip: true

        ColumnLayout {
            width: scroll.availableWidth
            spacing: 12

            Label {
                Layout.fillWidth: true
                font.pixelSize: 24
                font.bold: true
                text: qsTr("마시멜로 복구")
                Accessible.role: Accessible.Heading
                wrapMode: Text.Wrap
            }
            Label {
                Layout.fillWidth: true
                text: qsTr("셸이 시작되지 않을 때 환경을 점검하거나 보관된 설정을 선택해 복원할 수 있습니다.")
                wrapMode: Text.Wrap
            }
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: stateColumn.implicitHeight + 24
                color: "#FFF8F8"
                radius: 16
                ColumnLayout {
                    id: stateColumn
                    anchors.fill: parent
                    anchors.margins: 12
                    Label {
                        Layout.fillWidth: true
                        objectName: "recoveryState"
                        text: root.host.stateText
                        font.bold: true
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap
                    }
                    Label {
                        Layout.fillWidth: true
                        text: root.host.countText
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap
                    }
                }
            }
            Button {
                objectName: "refreshRecovery"
                Layout.fillWidth: true
                Layout.minimumHeight: 48
                text: qsTr("시작 상태 새로 고침")
                onClicked: root.host.refresh()
            }
            Button {
                objectName: "diagnoseRecovery"
                Layout.fillWidth: true
                Layout.minimumHeight: 48
                enabled: !root.host.busy
                text: root.host.busy ? qsTr("점검 중…") : qsTr("환경 점검")
                onClicked: root.host.diagnose()
            }
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: reportLabel.implicitHeight + 24
                radius: 16
                color: "#FFF8F8"
                Label {
                    id: reportLabel
                    objectName: "recoveryReport"
                    anchors.fill: parent
                    anchors.margins: 12
                    text: root.host.report
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    Accessible.name: text
                }
            }
            Button {
                objectName: "copyRecoveryReport"
                Layout.fillWidth: true
                Layout.minimumHeight: 48
                enabled: root.host.reportReady && !root.host.busy
                text: root.host.reportCopied ? qsTr("점검 결과 복사됨") : qsTr("점검 결과 복사")
                Accessible.name: qsTr("환경 점검 결과 클립보드에 복사")
                onClicked: root.host.copyReport(reportLabel.text)
            }
            RecoverySnapshots {
                Layout.fillWidth: true
                host: root.host
            }
            // The update recovery panel is optional until its installer
            // backend ships. Do not resolve the QML file on older bundles.
            Loader {
                id: updatePanel
                objectName: "updateRecoveryLoader"
                Layout.fillWidth: true
                visible: status === Loader.Ready
                Component.onCompleted: {
                    if (root.host.updateRecovery)
                        setSource(Qt.resolvedUrl("RecoveryUpdateStatus.qml"), { host: root.host.updateRecovery })
                }
                onLoaded: item.allowRefresh = Qt.binding(function() { return !root.host.busy })
            }
            Label {
                Layout.fillWidth: true
                text: qsTr("점검에서 발견된 문제를 해결한 후 일반 셸을 한 번 실행합니다. 실패하면 터미널에서 결과를 확인하세요.")
                wrapMode: Text.Wrap
            }
            CheckBox {
                id: confirmation
                objectName: "confirmRetry"
                Layout.fillWidth: true
                Layout.minimumHeight: 48
                text: qsTr("일반 셸 다시 실행 확인")
                enabled: root.host.canRetry
            }
            Button {
                objectName: "retryRecovery"
                Layout.fillWidth: true
                Layout.minimumHeight: 48
                text: qsTr("일반 셸 다시 실행")
                enabled: root.host.canRetry && confirmation.checked
                onClicked: root.host.requestRetry(confirmation.checked)
            }
            Button {
                objectName: "closeRecovery"
                Layout.fillWidth: true
                Layout.minimumHeight: 48
                text: qsTr("닫기")
                enabled: !root.host.snapshotBusy
                onClicked: root.close()
                Component.onCompleted: forceActiveFocus()
            }
        }
    }
}
