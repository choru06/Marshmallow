import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowConfirmDialog {
    id: dialog
    required property var host
    readonly property var info: host.compatInfo
    readonly property var inspection: info.inspection || ({})
    readonly property var candidates: info.candidates || []
    objectName: "filesCompatDialog"
    width: Math.min(620, parent.width - 32)
    height: Math.min(520, parent.height - 32)
    title: qsTr("호환 엔진 확인")
    cancelText: qsTr("닫기")
    confirmationVisible: false

    contentItem: ScrollView {
        id: scroll
        clip: true
        contentWidth: availableWidth
        ColumnLayout {
            width: scroll.availableWidth
            spacing: 8
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                text: dialog.info.name || ""
                heading: true
                textFormat: Text.PlainText
                wrapMode: Text.WrapAnywhere
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                text: dialog.info.loading ? qsTr("파일 형식과 엔진을 확인하는 중…")
                    : dialog.info.error || qsTr("실행이나 설치 없이 확인한 후보입니다. 실제 호환성은 확인하지 않았습니다.")
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                Accessible.role: Accessible.AlertMessage
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.inspection.format
                text: qsTr("형식: %1 · CPU: %2").arg(dialog.inspection.format || "—")
                    .arg(dialog.inspection.architecture || qsTr("알 수 없음"))
                wrapMode: Text.Wrap
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.info.auto_engine
                text: qsTr("기본 CLI 경로: %1").arg(dialog.info.auto_engine || "")
                wrapMode: Text.Wrap
            }
            Repeater {
                model: dialog.candidates
                delegate: MallowCard {
                    required property var modelData
                    theme: dialog.theme
                    Layout.fillWidth: true
                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 8
                        spacing: 4
                        MallowLabel {
                            theme: dialog.theme
                            Layout.fillWidth: true
                            heading: true
                            text: modelData.engine
                            textFormat: Text.PlainText
                        }
                        MallowLabel {
                            theme: dialog.theme
                            Layout.fillWidth: true
                            text: (modelData.status === "command-found" ? qsTr("명령 발견")
                                  : modelData.status === "file-required" ? qsTr("파일 권한 확인 필요")
                                  : qsTr("엔진 명령 없음"))
                                  + " · " + (modelData.operation === "install" ? qsTr("설치") : qsTr("실행"))
                                  + (modelData.requires_prefix ? qsTr(" · Wine 환경 필요") : "")
                            wrapMode: Text.Wrap
                        }
                    }
                    implicitHeight: 96
                }
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.inspection.format && dialog.candidates.length === 0
                text: qsTr("현재 지원하는 호환 엔진 후보가 없습니다.")
                wrapMode: Text.Wrap
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.inspection.format
                text: qsTr("실행하려면 Mallow Compat의 plan/run 명령을 사용하세요. 이 창에서는 프로그램을 시작하지 않습니다.")
                wrapMode: Text.Wrap
            }
        }
    }
}
