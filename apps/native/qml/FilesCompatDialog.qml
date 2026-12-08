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
    readonly property var recommendation: info.recommendation || ({})
    readonly property var preparation: info.preparation || ({})
    readonly property var installPlan: info.install_plan || ({})
    readonly property var plan: info.plan || null
    readonly property bool hasWine: candidates.some(item => item.requires_prefix)
    readonly property bool hasQemu: candidates.some(item => item.supports_sysroot === true)
    objectName: "filesCompatDialog"
    width: Math.min(620, parent.width - 32)
    height: Math.min(560, parent.height - 32)
    title: plan ? qsTr("호환 실행 계획 확인") : qsTr("호환 엔진 확인")
    cancelText: qsTr("닫기")
    confirmationVisible: !!plan && !host.busy && !host.compatRunning
    confirmationText: plan && plan.operation === "install" ? qsTr("설치 요청") : qsTr("실행 요청")
    onAccepted: host.confirmCompat()
    onOpened: {
        prefixField.text = ""
        sysrootField.text = ""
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
                text: dialog.info.name || ""
                heading: true
                textFormat: Text.PlainText
                wrapMode: Text.WrapAnywhere
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                text: dialog.info.loading ? qsTr("파일 형식과 엔진을 확인하는 중…")
                    : dialog.info.planning ? qsTr("실행 계획을 확인하는 중…")
                    : dialog.info.error || qsTr("후보와 실행 계획은 실제 호환성 보장이 아닙니다.")
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                Accessible.role: Accessible.AlertMessage
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.inspection.format && !dialog.plan
                text: qsTr("형식: %1 · CPU: %2").arg(dialog.inspection.format || "—")
                    .arg(dialog.inspection.architecture || qsTr("알 수 없음"))
                wrapMode: Text.Wrap
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.info.auto_engine && !dialog.plan
                text: qsTr("기본 CLI 경로: %1").arg(dialog.info.auto_engine || "")
                wrapMode: Text.Wrap
            }
            MallowLabel {
                objectName: "filesCompatRecommendation"
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.recommendation.message && !dialog.plan
                text: dialog.recommendation.engine
                    ? qsTr("추천 검토 경로: %1\n%2").arg(dialog.recommendation.engine).arg(dialog.recommendation.message || "")
                    : qsTr("추천 보류: %1").arg(dialog.recommendation.message || "")
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
            }
            MallowButton {
                objectName: "filesApkReadiness"
                theme: dialog.theme
                Layout.fillWidth: true
                visible: dialog.inspection.format === "apk-candidate" && !dialog.plan
                enabled: !dialog.host.busy && !dialog.host.compatRunning
                text: qsTr("Android 설치 준비 점검")
                onClicked: dialog.host.diagnoseApk()
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !dialog.plan && (!!dialog.info.readinessLoading || !!dialog.info.readinessError)
                text: dialog.info.readinessLoading ? qsTr("Android 환경을 조회하는 중…") : dialog.info.readinessError || ""
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
            }
            CompatPackageReadinessPanel {
                theme: dialog.theme
                Layout.fillWidth: true
                report: dialog.info.package_readiness || ({})
                visible: !dialog.plan && !!report.engine
            }
            CompatDependencySummary {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !dialog.plan && !!dialog.inspection.dependencies
                details: dialog.inspection.dependencies || ({})
            }
            MallowLabel {
                objectName: "filesCompatPreparation"
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.preparation.preparation && !dialog.plan
                text: qsTr("추가 준비: %1").arg(dialog.preparation.preparation || "")
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.installPlan.command && !dialog.plan
                text: qsTr("설치 후보 (직접 검토 후 터미널에서 실행): %1").arg(dialog.installPlan.command || "")
                textFormat: Text.PlainText
                wrapMode: Text.WrapAnywhere
            }
            MallowButton {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.preparation.documentation && !dialog.plan
                text: qsTr("추천 엔진 공식 준비 안내")
                onClicked: Qt.openUrlExternally(dialog.preparation.documentation)
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: dialog.hasWine && !dialog.plan
                text: qsTr("Wine 전용 환경 (이미 존재하는 사용자 소유 폴더)")
                wrapMode: Text.Wrap
            }
            MallowField {
                id: prefixField
                objectName: "filesCompatWinePrefix"
                theme: dialog.theme
                Layout.fillWidth: true
                visible: dialog.hasWine && !dialog.plan
                enabled: !dialog.host.busy
                placeholderText: qsTr("Wine prefix 경로")
                Accessible.name: qsTr("Wine 환경 경로")
            }
            MallowField {
                id: sysrootField
                objectName: "filesCompatGuestSysroot"
                theme: dialog.theme
                Layout.fillWidth: true
                visible: dialog.hasQemu && !dialog.plan
                enabled: !dialog.host.busy
                placeholderText: qsTr("QEMU 게스트 sysroot 절대 경로 (선택)")
                Accessible.name: placeholderText
                maximumLength: 4096
            }
            MallowButton {
                objectName: "filesElfLibraries"
                theme: dialog.theme
                Layout.fillWidth: true
                visible: dialog.inspection.format === "elf" && !dialog.plan
                enabled: !dialog.host.busy && !dialog.host.compatRunning && !sysrootField.inputMethodComposing
                text: qsTr("공유 라이브러리 후보 진단")
                onClicked: dialog.host.diagnoseElfLibraries(dialog.hasQemu ? sysrootField.text : "")
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !dialog.plan && dialog.info.elfInput === (dialog.hasQemu ? sysrootField.text : "")
                    && (!!dialog.info.elfLoading || !!dialog.info.elfError)
                text: dialog.info.elfLoading ? qsTr("ELF 의존성 후보를 확인하는 중…") : dialog.info.elfError || ""
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
            }
            CompatElfLibrariesPanel {
                theme: dialog.theme
                Layout.fillWidth: true
                report: dialog.info.elf_libraries || ({})
                visible: !dialog.plan && !!report.status
                    && dialog.info.elfInput === (dialog.hasQemu ? sysrootField.text : "")
            }
            Repeater {
                model: dialog.plan ? [] : dialog.candidates
                delegate: MallowCard {
                    id: candidateCard
                    required property var modelData
                    theme: dialog.theme
                    Layout.fillWidth: true
                    implicitHeight: candidateContent.implicitHeight + 16
                    ColumnLayout {
                        id: candidateContent
                        anchors.fill: parent
                        anchors.margins: 8
                        spacing: 4
                        MallowLabel {
                            theme: dialog.theme
                            Layout.fillWidth: true
                            heading: true
                            text: candidateCard.modelData.engine
                        }
                        MallowLabel {
                            theme: dialog.theme
                            Layout.fillWidth: true
                            text: (candidateCard.modelData.status === "command-found" ? qsTr("명령 발견")
                                  : candidateCard.modelData.status === "file-required" ? qsTr("파일 권한 확인 필요")
                                  : candidateCard.modelData.engine === "wine" ? qsTr("PATH에 Wine 없음 · 연결된 환경 확인 가능")
                                  : qsTr("엔진 명령 없음"))
                                  + " · " + (candidateCard.modelData.operation === "install" ? qsTr("설치") : qsTr("실행"))
                                  + (candidateCard.modelData.requires_prefix ? qsTr(" · Wine 환경 필요") : "")
                            wrapMode: Text.Wrap
                        }
                        MallowButton {
                            objectName: "filesCompatPlan_" + candidateCard.modelData.engine
                            theme: dialog.theme
                            Layout.fillWidth: true
                            enabled: !dialog.host.busy && !dialog.host.compatRunning
                                && (candidateCard.modelData.status !== "command-missing" || candidateCard.modelData.engine === "wine")
                                && (!candidateCard.modelData.requires_prefix || prefixField.text.trim().length > 0)
                                && (!candidateCard.modelData.supports_sysroot || !sysrootField.inputMethodComposing)
                            text: qsTr("계획 확인")
                            Accessible.name: qsTr("%1 계획 확인").arg(candidateCard.modelData.engine)
                            onClicked: dialog.host.planCompat(candidateCard.modelData.engine,
                                candidateCard.modelData.requires_prefix ? prefixField.text : "",
                                candidateCard.modelData.supports_sysroot ? sysrootField.text : "")
                        }
                    }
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
                visible: !!dialog.info.planError
                text: dialog.info.planError || ""
                Accessible.role: Accessible.AlertMessage
                wrapMode: Text.Wrap
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.plan
                heading: true
                text: dialog.plan ? qsTr("%1 · %2").arg(dialog.plan.engine)
                    .arg(dialog.plan.operation === "install" ? qsTr("설치 작업") : qsTr("실행 작업")) : ""
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.plan
                text: dialog.plan ? qsTr("실행 인수 (각 줄은 별도 인수):\n%1").arg(dialog.plan.argv.map(a => JSON.stringify(a)).join("\n")) : ""
                textFormat: Text.PlainText
                wrapMode: Text.WrapAnywhere
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.plan && !!dialog.plan.environment.WINEPREFIX
                text: dialog.plan ? qsTr("Wine 환경: %1").arg(dialog.plan.environment.WINEPREFIX || "")
                    + (dialog.plan.wine_engine_dir ? "\n" + qsTr("연결 엔진: %1").arg(dialog.plan.wine_engine_dir) : "") : ""
                wrapMode: Text.WrapAnywhere
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.plan
                text: qsTr("신뢰하는 파일만 실행하세요. 설치 프로그램일 수 있으며 사용자 파일을 변경할 수 있습니다. Wine 환경은 보안 샌드박스가 아닙니다. 설치나 실행 후 자동 재시도하지 않습니다.")
                wrapMode: Text.Wrap
            }
            MallowButton {
                objectName: "filesCompatDiscardPlan"
                theme: dialog.theme
                Layout.fillWidth: true
                visible: !!dialog.plan
                text: qsTr("다른 엔진 선택")
                onClicked: dialog.host.discardCompatPlan()
            }
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                visible: dialog.host.compatRunning
                text: qsTr("다른 호환 실행 호출이 진행 중입니다.")
                wrapMode: Text.Wrap
            }
        }
    }
}
