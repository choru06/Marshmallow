import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowConfirmDialog {
    id: dialog
    required property var host
    readonly property var info: host.setupInfo
    readonly property var distro: info.distribution || ({})
    property bool winePage: false
    property var selectedEngines: []
    readonly property var summary: info.summary || ({})
    readonly property var installPlan: info.install_plan || ({})
    readonly property var reviewed: installPlan.reviewed || ({})
    function clearSelection() {
        selectedEngines = []
        host.clearInstallPlan()
    }
    function toggleEngine(engine) {
        selectedEngines = selectedEngines.includes(engine)
            ? selectedEngines.filter(value => value !== engine)
            : selectedEngines.concat([engine])
        host.clearInstallPlan()
    }
    objectName: "compatSetupDialog"
    width: Math.min(680, parent.width - 24)
    height: Math.min(640, parent.height - 24)
    title: qsTr("런타임 준비")
    cancelText: qsTr("닫기")
    confirmationVisible: false
    onOpened: {
        winePage = false
        clearSelection()
        runtimeSearch.clear()
        host.diagnoseRuntimes()
    }

    contentItem: ColumnLayout {
        spacing: 8
        RowLayout {
            Layout.fillWidth: true
            MallowButton {
                theme: dialog.theme
                Layout.fillWidth: true
                text: qsTr("엔진 진단")
                enabled: !dialog.host.busy
                onClicked: {
                    dialog.winePage = false
                    dialog.clearSelection()
                    dialog.host.diagnoseRuntimes()
                }
            }
            MallowButton {
                theme: dialog.theme
                Layout.fillWidth: true
                text: qsTr("Wine 환경")
                enabled: !dialog.host.busy
                onClicked: {
                    dialog.winePage = true
                    dialog.clearSelection()
                    dialog.host.refreshPrefixes()
                }
            }
        }
        MallowLabel {
            theme: dialog.theme
            Layout.fillWidth: true
            visible: !dialog.winePage
            text: dialog.distro.id ? qsTr("%1 %2 · %3").arg(dialog.distro.id)
                .arg(dialog.distro.version || "").arg(dialog.info.architecture || "") : ""
            wrapMode: Text.Wrap
        }
        MallowLabel {
            theme: dialog.theme
            Layout.fillWidth: true
            text: dialog.winePage
                ? qsTr("새 빈 환경만 생성합니다. 초기화는 직접 확인한 CLI 명령으로 진행하세요.")
                : qsTr("명령 존재 여부만 확인합니다. 자동 설치·저장소 추가·권한 상승은 하지 않습니다.")
            wrapMode: Text.Wrap
        }
        MallowLabel {
            theme: dialog.theme
            Layout.fillWidth: true
            visible: !dialog.winePage && dialog.info.package_guidance === "manual-only"
            text: qsTr("이 호스트에는 자동 생성한 설치 후보 명령이 없습니다. 공식 안내를 확인하세요.")
            wrapMode: Text.Wrap
        }
        MallowLabel {
            theme: dialog.theme
            Layout.fillWidth: true
            visible: !dialog.winePage && !!dialog.info.summary
            text: qsTr("발견 %1 · 누락 %2 · 파일 기반 %3")
                .arg(dialog.summary["command-found"] || 0)
                .arg(dialog.summary["command-missing"] || 0)
                .arg(dialog.summary["file-required"] || 0)
            wrapMode: Text.Wrap
        }
        MallowField {
            id: runtimeSearch
            objectName: "compatRuntimeSearch"
            theme: dialog.theme
            Layout.fillWidth: true
            visible: !dialog.winePage
            placeholderText: qsTr("엔진 또는 명령 검색")
            Accessible.name: placeholderText
        }
        MallowSwitch {
            id: missingOnly
            theme: dialog.theme
            Layout.fillWidth: true
            visible: !dialog.winePage
            text: qsTr("누락 엔진만 보기")
        }
        MallowField {
            id: prefixName
            theme: dialog.theme
            Layout.fillWidth: true
            visible: dialog.winePage
            placeholderText: qsTr("새 환경 이름")
            Accessible.name: placeholderText
            maximumLength: 64
        }
        MallowButton {
            objectName: "compatCreatePrefix"
            theme: dialog.theme
            Layout.fillWidth: true
            visible: dialog.winePage
            enabled: !dialog.host.busy && /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(prefixName.text)
                && !prefixName.inputMethodComposing
            text: qsTr("빈 Wine 환경 생성")
            onClicked: {
                if (dialog.host.createPrefix(prefixName.text))
                    prefixName.clear()
            }
        }
        ListView {
            id: runtimeList
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: !dialog.winePage
            model: visible ? (dialog.info.engines || []).filter(row =>
                (!missingOnly.checked || row.status === "command-missing")
                && (row.engine + " " + row.command).toLowerCase().includes(runtimeSearch.text.trim().toLowerCase())) : []
            clip: true
            spacing: 8
            delegate: MallowCard {
                id: runtimeCard
                required property var modelData
                theme: dialog.theme
                width: runtimeList.width
                height: runtimeContent.implicitHeight + 16
                ColumnLayout {
                    id: runtimeContent
                    anchors.fill: parent
                    anchors.margins: 8
                    MallowLabel {
                        theme: dialog.theme
                        Layout.fillWidth: true
                        heading: true
                        text: runtimeCard.modelData.engine
                    }
                    MallowLabel {
                        theme: dialog.theme
                        Layout.fillWidth: true
                        text: runtimeCard.modelData.status === "command-found" ? qsTr("명령 발견 · 준비 상태 미검증")
                            : runtimeCard.modelData.status === "file-required" ? qsTr("파일 기반 실행")
                            : qsTr("명령 없음")
                    }
                    MallowLabel {
                        theme: dialog.theme
                        Layout.fillWidth: true
                        visible: !!(dialog.info.versions || {})[runtimeCard.modelData.engine]
                        text: {
                            const result = (dialog.info.versions || {})[runtimeCard.modelData.engine]
                            return result ? (result.version || qsTr("버전 확인 불가: %1").arg(result.status)) : ""
                        }
                        textFormat: Text.PlainText
                        wrapMode: Text.WrapAnywhere
                    }
                    MallowButton {
                        theme: dialog.theme
                        Layout.fillWidth: true
                        visible: runtimeCard.modelData.version_supported === true && runtimeCard.modelData.status === "command-found"
                        enabled: !dialog.host.busy
                        text: qsTr("버전 확인")
                        onClicked: dialog.host.queryRuntimeVersion(runtimeCard.modelData.engine)
                    }
                    MallowButton {
                        theme: dialog.theme
                        Layout.fillWidth: true
                        visible: !!runtimeCard.modelData.package
                        enabled: !dialog.host.busy
                        text: qsTr("배포판 패키지 버전 확인")
                        onClicked: dialog.host.queryPackageVersion(runtimeCard.modelData.engine)
                    }
                    MallowLabel {
                        theme: dialog.theme
                        Layout.fillWidth: true
                        visible: !!(dialog.info.package_versions || {})[runtimeCard.modelData.engine]
                        text: {
                            const result = (dialog.info.package_versions || {})[runtimeCard.modelData.engine]
                            if (!result)
                                return ""
                            const versions = result.versions || []
                            return qsTr("패키지 %1: %2").arg(result.package).arg(versions.length
                                ? versions.map(row => row.version + (row.architecture ? " (" + row.architecture + ")" : "")).join(", ")
                                : qsTr("정보 미확인 (%1)").arg(result.status))
                        }
                        textFormat: Text.PlainText
                        wrapMode: Text.WrapAnywhere
                    }
                    MallowLabel {
                        theme: dialog.theme
                        Layout.fillWidth: true
                        text: runtimeCard.modelData.preparation
                        wrapMode: Text.Wrap
                    }
                    MallowLabel {
                        theme: dialog.theme
                        Layout.fillWidth: true
                        visible: !!runtimeCard.modelData.install_command
                        text: runtimeCard.modelData.install_command
                        wrapMode: Text.WrapAnywhere
                    }
                    MallowButton {
                        theme: dialog.theme
                        Layout.fillWidth: true
                        visible: !!runtimeCard.modelData.install_command
                        enabled: !dialog.host.busy
                        text: qsTr("설치 후보 명령 복사")
                        onClicked: dialog.host.copyInstallHint(runtimeCard.modelData.engine)
                    }
                    MallowSwitch {
                        theme: dialog.theme
                        Layout.fillWidth: true
                        visible: !!runtimeCard.modelData.install_command
                        enabled: !dialog.host.busy
                        checked: dialog.selectedEngines.includes(runtimeCard.modelData.engine)
                        text: qsTr("묶음 설치 후보에 추가")
                        onToggled: dialog.toggleEngine(runtimeCard.modelData.engine)
                    }
                    MallowButton {
                        theme: dialog.theme
                        Layout.fillWidth: true
                        text: qsTr("공식 안내 열기")
                        onClicked: Qt.openUrlExternally(runtimeCard.modelData.documentation)
                    }
                }
            }
            ScrollBar.vertical: ScrollBar {}
        }
        MallowButton {
            objectName: "compatPreviewBatch"
            theme: dialog.theme
            Layout.fillWidth: true
            visible: !dialog.winePage
            enabled: !dialog.host.busy && dialog.selectedEngines.length > 0
            text: qsTr("선택 %1개 · 설치 후보 계획 확인").arg(dialog.selectedEngines.length)
            onClicked: dialog.host.previewInstallPlan(dialog.selectedEngines)
        }
        ScrollView {
            id: planPreview
            Layout.fillWidth: true
            Layout.preferredHeight: visible ? Math.min(112, planText.implicitHeight + 8) : 0
            visible: !dialog.winePage && !!dialog.installPlan.command
            contentWidth: availableWidth
            clip: true
            MallowLabel {
                id: planText
                theme: dialog.theme
                width: planPreview.availableWidth
                text: dialog.reviewed.can_apply
                    ? qsTr("재검증 설치 경로:\n%1\n\n수동 후보:\n%2").arg(dialog.reviewed.command || "").arg(dialog.installPlan.command || "")
                    : dialog.installPlan.command || ""
                textFormat: Text.PlainText
                wrapMode: Text.WrapAnywhere
            }
        }
        MallowLabel {
            theme: dialog.theme
            Layout.fillWidth: true
            visible: !dialog.winePage && !!dialog.installPlan.command
            text: qsTr("배포판의 저장소·업데이트 정책을 확인한 후 직접 실행하세요.")
            wrapMode: Text.Wrap
        }
        MallowButton {
            theme: dialog.theme
            Layout.fillWidth: true
            visible: !dialog.winePage && !!dialog.installPlan.command
            enabled: !dialog.host.busy
            text: qsTr("묶음 설치 후보 명령 전체 복사")
            onClicked: dialog.host.copyBatchInstallHint()
        }
        MallowButton {
            objectName: "compatCopyReviewedInstall"
            theme: dialog.theme
            Layout.fillWidth: true
            visible: !dialog.winePage && dialog.reviewed.can_apply === true
            enabled: !dialog.host.busy
            text: qsTr("재검증 설치 승인 명령 복사")
            onClicked: dialog.host.copyReviewedInstall()
        }
        ListView {
            id: prefixList
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: dialog.winePage
            model: visible ? (dialog.host.prefixInfo.prefixes || []) : []
            clip: true
            spacing: 8
            delegate: MallowCard {
                id: prefixCard
                required property var modelData
                theme: dialog.theme
                width: prefixList.width
                height: prefixContent.implicitHeight + 16
                ColumnLayout {
                    id: prefixContent
                    anchors.fill: parent
                    anchors.margins: 8
                    MallowLabel {
                        theme: dialog.theme
                        Layout.fillWidth: true
                        heading: true
                        text: prefixCard.modelData.name
                    }
                    MallowLabel {
                        theme: dialog.theme
                        Layout.fillWidth: true
                        text: prefixCard.modelData.state === "empty" ? qsTr("빈 환경")
                            : prefixCard.modelData.state === "layout-present" ? qsTr("기본 구조 발견 · 실행 미검증")
                            : qsTr("부분 구성 또는 상태 불명")
                        wrapMode: Text.Wrap
                    }
                    MallowButton {
                        theme: dialog.theme
                        Layout.fillWidth: true
                        enabled: !dialog.host.busy
                        text: qsTr("환경 경로 복사")
                        onClicked: dialog.host.copyPrefixPath(prefixCard.modelData.name)
                    }
                    MallowButton {
                        theme: dialog.theme
                        Layout.fillWidth: true
                        visible: prefixCard.modelData.state === "empty"
                        enabled: !dialog.host.busy
                        text: qsTr("초기화 계획 명령 복사")
                        onClicked: dialog.host.copyPrefixHint(prefixCard.modelData.name, "plan")
                    }
                    MallowButton {
                        theme: dialog.theme
                        Layout.fillWidth: true
                        visible: prefixCard.modelData.state === "empty"
                        enabled: !dialog.host.busy
                        text: qsTr("초기화 실행 명령 복사")
                        onClicked: dialog.host.copyPrefixHint(prefixCard.modelData.name, "initialize")
                    }
                }
            }
            ScrollBar.vertical: ScrollBar {}
        }
        MallowLabel {
            theme: dialog.theme
            Layout.fillWidth: true
            text: dialog.host.busy ? qsTr("준비 상태 확인 중…") : dialog.host.status
            wrapMode: Text.WrapAnywhere
            Accessible.role: Accessible.AlertMessage
        }
    }
}
