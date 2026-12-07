import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowConfirmDialog {
    id: dialog
    required property var host
    readonly property var info: host.vmControlInfo
    readonly property string vmState: info.status || "unknown"
    objectName: "compatVMControlDialog"
    title: qsTr("가상 머신 관리")
    width: Math.min(520, parent.width - 24)
    height: Math.min(580, parent.height - 24)
    cancelText: qsTr("닫기")
    confirmationVisible: false
    onOpened: {
        confirmReset.checked = false
        host.controlVM("status")
    }

    contentItem: ScrollView {
        id: scroll
        contentWidth: availableWidth
        clip: true
        ColumnLayout {
            width: scroll.availableWidth
            spacing: 8
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                heading: true
                text: !dialog.info.active ? qsTr("실행 호출 종료")
                    : dialog.vmState === "running" ? qsTr("실행 중")
                    : dialog.vmState === "paused" ? qsTr("일시정지")
                    : dialog.vmState === "shutdown-requested" ? qsTr("종료 요청 전달 · 완료 미확인")
                    : dialog.vmState === "reset-requested" ? qsTr("재설정 요청 전달 · 완료 미확인")
                    : dialog.vmState === "unavailable" ? qsTr("제어 연결 종료 · 게스트 상태 불명")
                    : qsTr("QMP 상태: %1").arg(dialog.vmState)
                wrapMode: Text.Wrap
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                text: qsTr("이 앱 센터에서 시작한 VM만 관리합니다. 창을 닫으면 VM은 계속 실행되지만 제어 연결은 재접속할 수 없습니다.")
                wrapMode: Text.Wrap
            }
            MallowButton {
                objectName: "compatVMControlRefresh"
                theme: dialog.theme
                Layout.fillWidth: true
                text: qsTr("상태 확인")
                enabled: dialog.info.active && !dialog.host.busy && dialog.vmState !== "unavailable"
                onClicked: dialog.host.controlVM("status")
            }
            MallowButton {
                objectName: "compatVMPause"
                theme: dialog.theme
                Layout.fillWidth: true
                text: qsTr("일시정지")
                enabled: dialog.info.active && !dialog.host.busy && dialog.vmState === "running"
                onClicked: dialog.host.controlVM("pause")
            }
            MallowButton {
                objectName: "compatVMResume"
                theme: dialog.theme
                Layout.fillWidth: true
                text: qsTr("재개")
                enabled: dialog.info.active && !dialog.host.busy && dialog.vmState === "paused"
                onClicked: dialog.host.controlVM("resume")
            }
            MallowButton {
                objectName: "compatVMShutdown"
                theme: dialog.theme
                Layout.fillWidth: true
                text: qsTr("정상 종료 요청 (ACPI)")
                enabled: dialog.info.active && !dialog.host.busy && dialog.vmState === "running"
                onClicked: dialog.host.controlVM("shutdown")
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                text: qsTr("게스트가 정상 종료 요청을 무시할 수 있습니다. 강제 종료로 자동 전환하지 않습니다.")
                wrapMode: Text.Wrap
            }
            CheckBox {
                id: confirmReset
                objectName: "compatVMResetConsent"
                Layout.fillWidth: true
                enabled: dialog.info.active && !dialog.host.busy && dialog.vmState === "running"
                text: qsTr("저장하지 않은 데이터 손실 위험을 확인했습니다.")
                onEnabledChanged: if (!enabled) checked = false
            }
            MallowButton {
                objectName: "compatVMReset"
                theme: dialog.theme
                Layout.fillWidth: true
                text: qsTr("하드웨어 재설정")
                enabled: confirmReset.enabled && confirmReset.checked
                onClicked: {
                    confirmReset.checked = false
                    dialog.host.controlVM("reset")
                }
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                text: dialog.host.busy ? qsTr("QMP 응답 확인 중…") : dialog.host.status
                wrapMode: Text.WrapAnywhere
                Accessible.role: Accessible.AlertMessage
            }
        }
    }
}
