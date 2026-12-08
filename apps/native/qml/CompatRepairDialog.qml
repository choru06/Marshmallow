import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowConfirmDialog {
    id: dialog
    required property var host
    readonly property var info: host.repairInfo || ({})
    readonly property var review: host.repairPlan || ({})
    readonly property bool reviewing: !!review.id
    readonly property var selected: engineBox.currentIndex >= 0 ? host.engines[engineBox.currentIndex] : null
    objectName: "compatRepairDialog"
    width: Math.min(620, parent.width - 24)
    height: Math.min(660, parent.height - 24)
    title: qsTr("등록 복구 / 실행 경로 변경")
    confirmationVisible: false
    cancelText: qsTr("닫기")
    property string loadedId: ""
    onClosed: {
        loadedId = ""
        host.cancelRepair()
    }
    onInfoChanged: {
        if (info.id && info.id !== loadedId && engineBox && targetField && prefixField && sysrootField && profileFields) {
            loadedId = info.id
            engineBox.currentIndex = host.engines.findIndex(row => row.id === info.current.engine)
            targetField.text = info.current.target || ""
            prefixField.text = info.current.prefix || ""
            sysrootField.text = info.current.sysroot || ""
            profileFields.reset(info.current.profile || null)
        }
    }
    function statusLabel(status) {
        if (status === "matched") return qsTr("일치")
        if (status === "changed") return qsTr("변경됨")
        if (status === "missing-or-unreadable") return qsTr("없거나 읽을 수 없음")
        return qsTr("해당 없음")
    }
    function routeText(route) {
        const p = route.profile || ({})
        return qsTr("엔진: %1\n대상: %2\nWine 환경: %3\n게스트 sysroot: %4\n실행 인수: %5\n작업 폴더: %6\nPython 가상환경: %7")
            .arg(route.engine || "—").arg(route.target || "—")
            .arg(route.prefix || "—").arg(route.sysroot || "—")
            .arg(JSON.stringify(p.args || [])).arg(p.cwd || "—").arg(p.venv || "—")
    }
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
                text: dialog.host.busy ? qsTr("등록 정보를 확인하는 중…") : dialog.host.status
                textFormat: Text.PlainText
                wrapMode: Text.WrapAnywhere
                Accessible.role: Accessible.AlertMessage
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.info.id
                heading: true
                text: dialog.info.name || ""
                textFormat: Text.PlainText
                wrapMode: Text.WrapAnywhere
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.info.checks
                text: dialog.info.checks ? qsTr("등록 대상: %1 · Wine 환경: %2 · 게스트 sysroot: %3")
                    .arg(dialog.statusLabel(dialog.info.checks.target))
                    .arg(dialog.statusLabel(dialog.info.checks.prefix))
                    .arg(dialog.statusLabel(dialog.info.checks.sysroot))
                    + (dialog.info.checks.profile ? qsTr(" · 실행 설정: %1").arg(dialog.statusLabel(dialog.info.checks.profile)) : "") : ""
                wrapMode: Text.Wrap
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.info.id && !dialog.reviewing
                text: qsTr("업데이트한 파일이나 새 실행 환경을 명시적으로 선택하세요. 앱 이름, ID, 메뉴 런처와 이력은 유지합니다.")
                wrapMode: Text.Wrap
            }
            ComboBox {
                id: engineBox
                objectName: "compatRepairEngine"
                Layout.fillWidth: true
                Layout.minimumHeight: dialog.theme.target
                model: dialog.host.engines
                textRole: "id"
                visible: !!dialog.info.id && !dialog.reviewing
                enabled: !dialog.host.busy && !dialog.host.running
                Accessible.name: qsTr("새 실행 엔진")
            }
            MallowField {
                id: targetField
                objectName: "compatRepairTarget"
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.info.id && !dialog.reviewing
                enabled: !dialog.host.busy && !dialog.host.running
                maximumLength: 4096
                placeholderText: dialog.selected && dialog.selected.target === "file" ? qsTr("프로그램 절대 경로")
                    : dialog.selected && dialog.selected.target === "scope" ? qsTr("환경/프로그램") : qsTr("앱 ID")
                Accessible.name: placeholderText
            }
            MallowField {
                id: prefixField
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.info.id && !dialog.reviewing && !!dialog.selected && dialog.selected.prefix
                enabled: !dialog.host.busy && !dialog.host.running
                maximumLength: 4096
                placeholderText: qsTr("Wine 환경 절대 경로")
                Accessible.name: placeholderText
            }
            MallowField {
                id: sysrootField
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.info.id && !dialog.reviewing && !!dialog.selected && dialog.selected.supports_sysroot
                enabled: !dialog.host.busy && !dialog.host.running
                maximumLength: 4096
                placeholderText: qsTr("게스트 sysroot 절대 경로 (선택)")
                Accessible.name: placeholderText
            }
            CompatLaunchProfileFields {
                id: profileFields
                objectPrefix: "compatRepairProfile"
                theme: dialog.theme
                Layout.fillWidth: true
                supported: !!dialog.selected && dialog.selected.supports_profile
                python: !!dialog.selected && dialog.selected.id === "python"
                visible: !!dialog.info.id && !dialog.reviewing && supported
                enabled: !dialog.host.busy && !dialog.host.running
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.info.id && !dialog.reviewing && !!dialog.info.current.profile
                    && !!dialog.selected && !dialog.selected.supports_profile
                text: qsTr("선택한 엔진은 사용자 실행 설정을 지원하지 않아 새 등록에서 제거됩니다.")
                wrapMode: Text.Wrap
            }
            MallowButton {
                objectName: "compatRepairPreview"
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.info.id && !dialog.reviewing
                enabled: !dialog.host.busy && !dialog.host.running && !!dialog.selected
                    && targetField.text.length > 0 && (!dialog.selected.prefix || prefixField.text.length > 0)
                    && !targetField.inputMethodComposing && !prefixField.inputMethodComposing && !sysrootField.inputMethodComposing
                    && profileFields.valid
                text: qsTr("변경 계획 확인")
                onClicked: dialog.host.previewRepair(dialog.info.id, dialog.selected.id, targetField.text,
                    dialog.selected.prefix ? prefixField.text : "", dialog.selected.supports_sysroot ? sysrootField.text : "",
                    profileFields.profileJson)
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: dialog.reviewing
                text: dialog.reviewing ? qsTr("이전 등록\n%1").arg(dialog.routeText(dialog.review.current)) : ""
                textFormat: Text.PlainText
                wrapMode: Text.WrapAnywhere
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: dialog.reviewing
                text: dialog.reviewing ? qsTr("새 등록\n%1").arg(dialog.routeText(dialog.review.proposed)) : ""
                textFormat: Text.PlainText
                wrapMode: Text.WrapAnywhere
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: dialog.reviewing
                text: dialog.reviewing ? qsTr("새 실행 인수 (각 줄은 별도 인수):\n%1\n환경: %2")
                    .arg(dialog.review.plan.argv.map(a => JSON.stringify(a)).join("\n"))
                    .arg(JSON.stringify(dialog.review.plan.environment)) : ""
                textFormat: Text.PlainText
                wrapMode: Text.WrapAnywhere
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: dialog.reviewing
                text: dialog.reviewing ? (dialog.review.recipe_action === "drop"
                    ? qsTr("다른 엔진으로 전환하면 Wine 전용 실행 설정은 제거됩니다. 기존 Wine 폴더와 앱 데이터는 보존됩니다.")
                    : qsTr("기존 실행 이력은 보존됩니다. 새 등록은 이전 실행 승인을 무효화합니다. 프로그램은 실행하지 않습니다.")) : ""
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
            }
            MallowButton {
                objectName: "compatRepairApply"
                theme: dialog.theme
                Layout.fillWidth: true
                visible: dialog.reviewing && dialog.review.changed === true
                enabled: !dialog.host.busy && !dialog.host.running
                text: qsTr("검토한 등록 변경 저장")
                onClicked: dialog.host.applyRepair(dialog.review.id)
            }
            MallowButton {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: dialog.reviewing
                enabled: !dialog.host.busy
                text: qsTr("다시 편집")
                onClicked: dialog.host.discardRepairPlan()
            }
        }
    }
}
