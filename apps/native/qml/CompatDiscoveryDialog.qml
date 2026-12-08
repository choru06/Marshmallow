import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowConfirmDialog {
    id: dialog
    required property var host
    readonly property var discoverySnapshot: host.discovery
    readonly property var readiness: host.waydroidReadiness || ({})
    objectName: "compatDiscoveryDialog"
    width: Math.min(640, parent.width - 24)
    height: Math.min(620, parent.height - 24)
    title: qsTr("설치된 앱 탐색")
    cancelText: qsTr("닫기")
    confirmationVisible: false
    onClosed: host.clearWaydroidReadiness()
    contentItem: ColumnLayout {
        spacing: 8
        MallowLabel {
            theme: dialog.theme
            Layout.fillWidth: true
            text: qsTr("조회할 원본을 선택하세요. 앱이나 세션을 자동 시작하지 않습니다.")
            wrapMode: Text.Wrap
        }
        RowLayout {
            Layout.fillWidth: true
            MallowButton {
                objectName: "compatDiscoverFlatpak"
                theme: dialog.theme
                Layout.fillWidth: true
                text: qsTr("Flatpak")
                enabled: !dialog.host.busy
                onClicked: dialog.host.discoverApps("flatpak")
            }
            MallowButton {
                objectName: "compatDiscoverAndroid"
                theme: dialog.theme
                Layout.fillWidth: true
                text: qsTr("Android")
                enabled: !dialog.host.busy
                onClicked: dialog.host.discoverApps("android")
            }
        }
        MallowButton {
            objectName: "compatCheckWaydroid"
            theme: dialog.theme
            Layout.fillWidth: true
            text: qsTr("Android 환경 준비 점검")
            enabled: !dialog.host.busy
            onClicked: dialog.host.checkWaydroid()
        }
        MallowField {
            id: winePrefix
            theme: dialog.theme
            Layout.fillWidth: true
            placeholderText: qsTr("기존 Wine 환경 절대 경로")
            Accessible.name: placeholderText
            maximumLength: 4096
        }
        MallowButton {
            objectName: "compatDiscoverWine"
            theme: dialog.theme
            Layout.fillWidth: true
            text: qsTr("Wine 프로그램 탐색")
            enabled: !dialog.host.busy && winePrefix.text.length > 0 && !winePrefix.inputMethodComposing
            onClicked: dialog.host.discoverWine(winePrefix.text)
        }
        MallowLabel {
            theme: dialog.theme
            Layout.fillWidth: true
            visible: dialog.discoverySnapshot.source === "wine"
            text: qsTr("Program Files의 PE 실행 파일 후보입니다. 설치 여부나 호환성을 보장하지 않습니다.")
            wrapMode: Text.Wrap
        }
        MallowLabel {
            theme: dialog.theme
            Layout.fillWidth: true
            text: dialog.host.busy ? qsTr("조회 또는 등록 중…")
                : dialog.discoverySnapshot.status ? qsTr("조회 상태: %1").arg(dialog.discoverySnapshot.status) : ""
            wrapMode: Text.Wrap
        }
        MallowLabel {
            theme: dialog.theme
            Layout.fillWidth: true
            visible: dialog.discoverySnapshot.source === "android"
            text: qsTr("Waydroid 세션과 컨테이너가 실행 중일 때만 조회합니다.")
            wrapMode: Text.Wrap
        }
        MallowLabel {
            theme: dialog.theme
            Layout.fillWidth: true
            visible: dialog.discoverySnapshot.limited === true || (dialog.discoverySnapshot.invalid_count || 0) > 0
            text: qsTr("일부 결과는 제한 또는 잘못된 형식 때문에 제외되었습니다.")
            wrapMode: Text.Wrap
        }
        ScrollView {
            id: readinessScroll
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: !!dialog.readiness.engine
            clip: true
            contentWidth: availableWidth
            ColumnLayout {
                width: readinessScroll.availableWidth
                CompatPackageReadinessPanel {
                    theme: dialog.theme
                    Layout.fillWidth: true
                    report: dialog.readiness
                }
                MallowButton {
                    objectName: "compatCopyWaydroidHint"
                    theme: dialog.theme
                    Layout.fillWidth: true
                    visible: dialog.readiness.session_start_hint === "waydroid session start"
                    enabled: !dialog.host.busy
                    text: qsTr("세션 시작 후보 명령 복사")
                    onClicked: dialog.host.copyWaydroidSessionHint()
                }
            }
        }
        ListView {
            id: apps
            visible: !dialog.readiness.engine
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: 8
            model: dialog.discoverySnapshot.apps || []
            delegate: MallowCard {
                id: card
                required property var modelData
                required property int index
                theme: dialog.theme
                width: apps.width
                height: content.implicitHeight + 16
                ColumnLayout {
                    id: content
                    anchors.fill: parent
                    anchors.margins: 8
                    MallowLabel {
                        theme: dialog.theme
                        Layout.fillWidth: true
                        heading: true
                        text: card.modelData.name
                        wrapMode: Text.WrapAnywhere
                    }
                    MallowLabel {
                        theme: dialog.theme
                        Layout.fillWidth: true
                        text: card.modelData.engine + " · " + card.modelData.target
                        wrapMode: Text.WrapAnywhere
                    }
                    MallowButton {
                        objectName: "compatRegisterDiscovered" + card.index
                        theme: dialog.theme
                        Layout.fillWidth: true
                        enabled: !dialog.host.busy
                        text: qsTr("내 앱에 등록")
                        onClicked: dialog.host.registerDiscovered(card.modelData.engine, card.modelData.target)
                    }
                }
            }
            ScrollBar.vertical: ScrollBar {}
        }
        MallowLabel {
            theme: dialog.theme
            Layout.fillWidth: true
            visible: !dialog.host.busy && apps.count === 0 && !dialog.readiness.engine
            text: qsTr("표시할 후보가 없습니다.")
            wrapMode: Text.Wrap
        }
        MallowLabel {
            theme: dialog.theme
            Layout.fillWidth: true
            text: dialog.host.status
            wrapMode: Text.WrapAnywhere
            Accessible.role: Accessible.AlertMessage
        }
    }
}
