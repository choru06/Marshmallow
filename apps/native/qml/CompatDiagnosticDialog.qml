import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowConfirmDialog {
    id: dialog
    required property var host
    readonly property var report: host.appDiagnostic
    readonly property var inspection: report.inspection || ({})
    readonly property var preparation: report.preparation || ({})
    readonly property var recommendation: report.recommendation || ({})
    objectName: "compatDiagnosticDialog"
    width: Math.min(580, parent.width - 24)
    height: Math.min(580, parent.height - 24)
    title: qsTr("등록 앱 호환성 진단")
    cancelText: qsTr("닫기")
    confirmationVisible: false
    onClosed: {
        experiencePanel.clearFor = ""
        componentPanel.reset()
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
                heading: true
                text: dialog.report.name || qsTr("앱 진단")
                textFormat: Text.PlainText
                wrapMode: Text.WrapAnywhere
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                text: dialog.host.busy ? qsTr("진단 중…") : dialog.host.status
                textFormat: Text.PlainText
                wrapMode: Text.WrapAnywhere
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.report.engine
                text: qsTr("등록 엔진: %1 · %2").arg(dialog.report.engine || "").arg(
                    dialog.preparation.status === "command-found" ? qsTr("명령 발견")
                    : dialog.preparation.status === "command-missing" ? qsTr("명령 없음")
                    : dialog.preparation.status === "file-required" ? qsTr("파일 기반") : qsTr("상태 불명"))
                textFormat: Text.PlainText
                wrapMode: Text.WrapAnywhere
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.preparation.preparation
                text: dialog.preparation.preparation || ""
                textFormat: Text.PlainText
                wrapMode: Text.WrapAnywhere
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.preparation.install_command
                text: qsTr("설치 후보: %1").arg(dialog.preparation.install_command || "")
                textFormat: Text.PlainText
                wrapMode: Text.WrapAnywhere
            }
            MallowButton {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.preparation.documentation
                text: qsTr("공식 준비 안내")
                onClicked: Qt.openUrlExternally(dialog.preparation.documentation)
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.inspection.format
                text: qsTr("형식: %1 · CPU: %2").arg(dialog.inspection.format || "").arg(dialog.inspection.architecture || "—")
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.recommendation.message
                text: dialog.recommendation.engine
                    ? qsTr("추천 검토 경로: %1\n%2").arg(dialog.recommendation.engine).arg(dialog.recommendation.message || "")
                    : qsTr("추천 보류: %1").arg(dialog.recommendation.message || "")
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.report.sysroot
                text: dialog.report.sysroot ? qsTr("게스트 sysroot: %1\n%2").arg(dialog.report.sysroot.path)
                    .arg(dialog.report.sysroot.status === "loader-reviewed" ? qsTr("로더 메타데이터 확인") : qsTr("로더 확인 불가")) : ""
                textFormat: Text.PlainText
                wrapMode: Text.WrapAnywhere
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.report.scoped_inventory
                readonly property var scope: dialog.report.scoped_inventory || ({})
                text: qsTr("환경 대상: %1\n%2\n환경 상태: %3 · 조회: %4")
                    .arg(scope.target || "—")
                    .arg(scope.status === "reported-program" ? qsTr("프로그램 이름이 보고됨")
                         : scope.status === "scope-reported-command-unchecked" ? qsTr("환경 보고됨 · 내부 명령 미검증")
                         : scope.status === "not-in-reported-programs" ? qsTr("조회된 프로그램 목록에 없음")
                         : scope.status === "scope-not-reported" ? qsTr("조회된 환경 목록에 없음")
                         : qsTr("확인 불가"))
                    .arg(scope.environment_state || "—").arg(scope.observation || "—")
                textFormat: Text.PlainText
                wrapMode: Text.WrapAnywhere
            }
            CompatElfLibrariesPanel {
                theme: dialog.theme
                Layout.fillWidth: true
                report: dialog.report.elf_libraries || ({})
                visible: !!report.status
            }
            CompatDependencySummary {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.inspection.dependencies
                details: dialog.inspection.dependencies || ({})
            }
            CompatPackageReadinessPanel {
                theme: dialog.theme
                Layout.fillWidth: true
                report: dialog.report.package_readiness || ({})
                visible: !!report.engine
            }
            CompatComponentPanel {
                id: componentPanel
                theme: dialog.theme
                Layout.fillWidth: true
                visible: dialog.report.engine === "wine"
                host: dialog.host
                appId: dialog.report.id || ""
                info: dialog.report.components || ({})
                plan: dialog.report.component_plan || ({})
                hints: (dialog.inspection.dependencies || ({})).component_candidates || []
            }
            CompatWineRecipeEditor {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.report.wine_recipe
                host: dialog.host
                recipeInfo: dialog.report.wine_recipe || ({})
            }
            CompatExperiencePanel {
                id: experiencePanel
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.report.id
                host: dialog.host
                appId: dialog.report.id || ""
                experience: dialog.report.experience || ({})
            }
        }
    }
}
