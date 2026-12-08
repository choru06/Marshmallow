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
    objectName: "compatSetupDialog"
    width: Math.min(680, parent.width - 24)
    height: Math.min(640, parent.height - 24)
    title: qsTr("런타임 준비")
    cancelText: qsTr("닫기")
    confirmationVisible: false
    onOpened: {
        winePage = false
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
            model: visible ? (dialog.info.engines || []) : []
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
