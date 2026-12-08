import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

ColumnLayout {
    id: panel
    required property var theme
    required property var host
    required property string appId
    required property var info
    required property var plan
    required property var hints
    property var selected: []
    property bool expanded: false
    readonly property bool ready: info.status === "reviewable" && info.tools_present
        && info.tools_present.wine && info.tools_present.wineserver && info.tools_present.winetricks
    readonly property bool matches: !!backupName && !!plan.apply_command && plan.backup === backupName.text
        && JSON.stringify((plan.verbs || []).slice().sort()) === JSON.stringify(selected.slice().sort())
    function reset() {
        selected = []
        expanded = false
        if (backupName)
            backupName.clear()
        if (host)
            host.clearComponentPlan()
    }
    onAppIdChanged: reset()
    MallowLabel {
        theme: panel.theme
        Layout.fillWidth: true
        heading: true
        text: qsTr("Windows 구성요소 준비")
    }
    MallowLabel {
        theme: panel.theme
        Layout.fillWidth: true
        text: qsTr("직접 import는 검토 후보일 뿐입니다. 설치 전 새 오프라인 백업을 생성하고 검증합니다. 공유 환경의 다른 앱에도 영향을 줄 수 있습니다.")
        wrapMode: Text.Wrap
    }
    MallowLabel {
        theme: panel.theme
        Layout.fillWidth: true
        visible: panel.info.status !== "reviewable"
        text: qsTr("초기화한 시스템 Wine 관리 환경에서만 적용할 수 있습니다. 외부 환경이나 연결 번들은 수동으로 준비하세요.")
        wrapMode: Text.Wrap
    }
    MallowLabel {
        theme: panel.theme
        Layout.fillWidth: true
        visible: panel.info.status === "reviewable" && !panel.ready
        text: qsTr("신뢰하는 배포판 Wine 및 Winetricks 패키지를 설치해 주세요.")
        wrapMode: Text.Wrap
    }
    MallowButton {
        theme: panel.theme
        Layout.fillWidth: true
        text: qsTr("Winetricks 공식 문서")
        onClicked: Qt.openUrlExternally("https://github.com/Winetricks/winetricks")
    }
    MallowLabel {
        theme: panel.theme
        Layout.fillWidth: true
        visible: panel.info.status === "reviewable"
        text: qsTr("관리 환경: %1 · 기록: %2").arg(panel.info.prefix || "").arg(
            (panel.info.log || ({})).status === "reported"
                ? ((panel.info.log.recorded || []).join(", ") || qsTr("알려진 기록 없음"))
                : qsTr("미확인"))
        textFormat: Text.PlainText
        wrapMode: Text.WrapAnywhere
    }
    MallowButton {
        theme: panel.theme
        Layout.fillWidth: true
        visible: panel.ready
        text: panel.expanded ? qsTr("구성요소 선택 닫기") : qsTr("설치 구성요소 선택")
        onClicked: panel.expanded = !panel.expanded
    }
    Repeater {
        model: panel.expanded && panel.ready ? panel.info.components || [] : []
        delegate: MallowSwitch {
            required property var modelData
            theme: panel.theme
            Layout.fillWidth: true
            enabled: !panel.host.busy && !panel.host.running
            checked: panel.selected.includes(modelData.verb)
            text: modelData.label + (panel.hints.some(row => row.verb === modelData.verb) ? qsTr(" · import 후보") : "")
            onToggled: {
                panel.selected = checked ? panel.selected.concat([modelData.verb])
                    : panel.selected.filter(value => value !== modelData.verb)
                panel.host.clearComponentPlan()
            }
        }
    }
    MallowField {
        id: backupName
        objectName: "compatComponentBackup"
        theme: panel.theme
        Layout.fillWidth: true
        visible: panel.expanded && panel.ready
        enabled: !panel.host.busy
        placeholderText: qsTr("새 백업 이름")
        Accessible.name: placeholderText
        maximumLength: 64
        onTextEdited: panel.host.clearComponentPlan()
    }
    MallowButton {
        objectName: "compatComponentPreview"
        theme: panel.theme
        Layout.fillWidth: true
        visible: panel.expanded && panel.ready
        enabled: !panel.host.busy && !panel.host.running && !backupName.inputMethodComposing
            && /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(backupName.text) && panel.selected.length > 0
            && (!panel.selected.includes("dotnet48") || panel.selected.length === 1)
        text: qsTr("백업 포함 설치 계획 검토")
        onClicked: panel.host.previewComponentPlan(panel.appId, backupName.text, panel.selected)
    }
    MallowLabel {
        theme: panel.theme
        Layout.fillWidth: true
        visible: panel.expanded && panel.matches
        text: qsTr("새 백업: %1\n실행 명령: %2\n모든 Wine 앱을 종료하고 직접 검토하세요. 다운로드/라이선스 확인이 필요할 수 있습니다.")
            .arg(panel.plan.backup || "").arg((panel.plan.argv || []).join(" "))
        textFormat: Text.PlainText
        wrapMode: Text.WrapAnywhere
    }
    MallowButton {
        theme: panel.theme
        Layout.fillWidth: true
        visible: panel.expanded && panel.matches
        enabled: !panel.host.busy && !panel.host.running
        text: qsTr("재검증 설치 승인 명령 복사")
        onClicked: panel.host.copyComponentApproval(panel.appId, backupName.text, panel.selected)
    }
}
