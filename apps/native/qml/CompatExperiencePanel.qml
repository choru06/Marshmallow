import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

ColumnLayout {
    id: panel
    required property var theme
    required property var host
    required property string appId
    required property var experience
    readonly property var verdicts: ["untested", "works", "partial", "fails"]
    property string clearFor: ""
    onAppIdChanged: clearFor = ""
    MallowLabel {
        theme: panel.theme
        Layout.fillWidth: true
        heading: true
        text: qsTr("이 PC의 실행 이력 및 호환성 평가")
        wrapMode: Text.Wrap
    }
    MallowLabel {
        theme: panel.theme
        Layout.fillWidth: true
        text: qsTr("최근 20건의 반환 코드와 직접 평가만 저장합니다. 코드 0도 정상 작동을 보장하지 않으며 과거 계획은 현재 환경에 적용되지 않습니다.")
        wrapMode: Text.Wrap
    }
    MallowLabel {
        theme: panel.theme
        Layout.fillWidth: true
        visible: (panel.experience.runs || []).length === 0
        text: panel.experience.status === "unavailable" ? qsTr("이력을 읽지 못했습니다.")
            : qsTr("기록된 실행 호출이 없습니다.")
        wrapMode: Text.Wrap
    }
    Repeater {
        model: panel.experience.runs || []
        delegate: MallowCard {
            id: entry
            required property var modelData
            theme: panel.theme
            Layout.fillWidth: true
            implicitHeight: content.implicitHeight + 16
            ColumnLayout {
                id: content
                anchors.fill: parent
                anchors.margins: 8
                MallowLabel {
                    theme: panel.theme
                    Layout.fillWidth: true
                    text: Qt.formatDateTime(new Date(entry.modelData.ended_at * 1000), "yyyy-MM-dd HH:mm")
                    wrapMode: Text.Wrap
                }
                MallowLabel {
                    theme: panel.theme
                    Layout.fillWidth: true
                    text: qsTr("반환 코드 %1 · %2초").arg(entry.modelData.returncode)
                        .arg((entry.modelData.duration_ms / 1000).toFixed(1))
                    wrapMode: Text.Wrap
                }
                MallowLabel {
                    theme: panel.theme
                    Layout.fillWidth: true
                    text: entry.modelData.current_plan === true ? qsTr("현재 실행 계획과 일치")
                        : entry.modelData.current_plan === false ? qsTr("이전 실행 계획")
                        : qsTr("현재 계획 비교 불가")
                    wrapMode: Text.Wrap
                }
                ComboBox {
                    id: verdict
                    Layout.fillWidth: true
                    Layout.minimumHeight: panel.theme.target
                    enabled: !panel.host.busy && !panel.host.running
                    Accessible.name: qsTr("이 실행에 대한 사용자 호환성 평가")
                    model: [qsTr("미평가"), qsTr("정상 사용"), qsTr("부분 작동"), qsTr("작동하지 않음")]
                    currentIndex: Math.max(0, panel.verdicts.indexOf(entry.modelData.verdict))
                }
                MallowButton {
                    theme: panel.theme
                    Layout.fillWidth: true
                    enabled: !panel.host.busy && !panel.host.running
                    text: qsTr("평가 저장")
                    onClicked: panel.host.rateAppRun(panel.appId, entry.modelData.id, panel.verdicts[verdict.currentIndex])
                }
            }
        }
    }
    MallowButton {
        objectName: "compatClearHistory"
        theme: panel.theme
        Layout.fillWidth: true
        visible: (panel.experience.runs || []).length > 0 || panel.experience.status === "unavailable"
        enabled: !panel.host.busy && !panel.host.running
        text: panel.clearFor === panel.appId ? qsTr("확인: 이 앱의 이력 삭제") : qsTr("이 앱의 이력 삭제…")
        onClicked: {
            if (panel.clearFor === panel.appId) {
                panel.host.clearAppHistory(panel.appId)
                panel.clearFor = ""
            } else panel.clearFor = panel.appId
        }
    }
    MallowButton {
        theme: panel.theme
        Layout.fillWidth: true
        visible: panel.clearFor !== ""
        text: qsTr("삭제 취소")
        onClicked: panel.clearFor = ""
    }
}
