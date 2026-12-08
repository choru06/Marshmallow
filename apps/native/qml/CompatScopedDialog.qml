import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowConfirmDialog {
    id: dialog
    required property var host
    readonly property var snapshot: host.scopedDiscovery
    readonly property string engine: snapshot.engine || ""
    readonly property string selected: snapshot.selected || ""
    readonly property bool usable: snapshot.status === "snapshot" || snapshot.status === "partial"
    readonly property bool selectedUsable: usable && selected.length > 0
        && (snapshot.environments || []).some(row => row.name === selected)
    objectName: "compatScopedDialog"
    width: Math.min(640, parent.width - 24)
    height: Math.min(640, parent.height - 24)
    title: qsTr("외부 실행 환경 탐색")
    cancelText: qsTr("닫기")
    confirmationVisible: false
    onClosed: {
        host.clearScopedDiscovery()
        commandField.text = ""
    }
    contentItem: ColumnLayout {
        spacing: 8
        MallowLabel {
            theme: dialog.theme
            Layout.fillWidth: true
            text: qsTr("환경 목록을 먼저 조회한 뒤 직접 선택하세요. 프로그램 실행·설치·컨테이너 진입은 요청하지 않습니다.")
            wrapMode: Text.Wrap
        }
        ComboBox {
            id: engines
            objectName: "compatScopeEngine"
            Layout.fillWidth: true
            Layout.minimumHeight: dialog.theme.target
            model: ["bottles", "bottles-flatpak", "distrobox"]
            enabled: !dialog.host.busy
            Accessible.name: qsTr("외부 실행 엔진")
            onActivated: {
                dialog.host.clearScopedDiscovery()
                commandField.text = ""
            }
        }
        MallowButton {
            objectName: "compatScopeList"
            theme: dialog.theme
            Layout.fillWidth: true
            enabled: !dialog.host.busy
            text: qsTr("환경 목록 조회")
            onClicked: {
                commandField.text = ""
                dialog.host.discoverScopes(engines.currentText, "")
            }
        }
        MallowLabel {
            theme: dialog.theme
            Layout.fillWidth: true
            visible: !!dialog.snapshot.status || dialog.host.busy
            text: dialog.host.busy ? qsTr("조회 또는 등록 중…")
                : qsTr("조회 상태: %1 · 제외 항목: %2").arg(dialog.snapshot.status || "—")
                    .arg(dialog.snapshot.invalid_count || 0)
            textFormat: Text.PlainText
            wrapMode: Text.WrapAnywhere
        }
        MallowLabel {
            theme: dialog.theme
            Layout.fillWidth: true
            visible: dialog.selected.length > 0
            heading: true
            text: qsTr("선택 환경: %1").arg(dialog.selected)
            textFormat: Text.PlainText
            wrapMode: Text.WrapAnywhere
        }
        MallowButton {
            theme: dialog.theme
            Layout.fillWidth: true
            visible: dialog.selected.length > 0
            enabled: !dialog.host.busy
            text: qsTr("선택 환경 다시 조회")
            onClicked: dialog.host.discoverScopes(dialog.engine, dialog.selected)
        }
        ListView {
            id: listing
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: 8
            visible: !dialog.selected || dialog.engine !== "distrobox"
            model: dialog.selected ? (dialog.snapshot.apps || []) : (dialog.snapshot.environments || [])
            delegate: MallowCard {
                id: card
                required property var modelData
                required property int index
                theme: dialog.theme
                width: listing.width
                height: cardContent.implicitHeight + 16
                ColumnLayout {
                    id: cardContent
                    anchors.fill: parent
                    anchors.margins: 8
                    MallowLabel {
                        theme: dialog.theme
                        Layout.fillWidth: true
                        heading: true
                        text: card.modelData.name
                        textFormat: Text.PlainText
                        wrapMode: Text.WrapAnywhere
                    }
                    MallowLabel {
                        theme: dialog.theme
                        Layout.fillWidth: true
                        text: dialog.selected ? card.modelData.target
                            : (card.modelData.state || "—") + (card.modelData.image ? " · " + card.modelData.image : "")
                        textFormat: Text.PlainText
                        wrapMode: Text.WrapAnywhere
                    }
                    MallowButton {
                        objectName: (dialog.selected ? "compatScopeRegister" : "compatScopeSelect") + card.index
                        theme: dialog.theme
                        Layout.fillWidth: true
                        enabled: dialog.usable && !dialog.host.busy
                        text: dialog.selected ? qsTr("내 앱에 등록") : qsTr("환경 선택")
                        onClicked: {
                            if (dialog.selected)
                                dialog.host.registerScoped(card.modelData.target)
                            else
                                dialog.host.discoverScopes(dialog.engine, card.modelData.name)
                        }
                    }
                }
            }
            ScrollBar.vertical: ScrollBar {}
        }
        MallowLabel {
            theme: dialog.theme
            Layout.fillWidth: true
            visible: !dialog.host.busy && !!dialog.snapshot.status && listing.visible && listing.count === 0
            text: qsTr("보고된 후보가 없습니다. 조회 실패 또는 지원하지 않는 이름 형식일 수 있습니다.")
            wrapMode: Text.Wrap
        }
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: dialog.selected.length > 0 && dialog.engine === "distrobox"
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                text: qsTr("컨테이너 내부 프로그램은 조회하지 않습니다. 알고 있는 명령 이름을 직접 입력하세요. 실행 시 컨테이너가 시작될 수 있습니다.")
                wrapMode: Text.Wrap
            }
            MallowField {
                id: commandField
                objectName: "compatScopeCommand"
                theme: dialog.theme
                Layout.fillWidth: true
                maximumLength: 128
                placeholderText: qsTr("프로그램 명령 이름 (예: krita)")
                Accessible.name: placeholderText
            }
            MallowButton {
                objectName: "compatScopeRegisterCommand"
                theme: dialog.theme
                Layout.fillWidth: true
                enabled: dialog.selectedUsable && !dialog.host.busy
                    && !commandField.inputMethodComposing && /^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$/.test(commandField.text)
                text: qsTr("명시한 명령 등록 (설치 미검증)")
                onClicked: dialog.host.registerScoped(dialog.selected + "/" + commandField.text)
            }
            Item { Layout.fillHeight: true }
        }
        MallowLabel {
            theme: dialog.theme
            Layout.fillWidth: true
            text: dialog.host.status
            textFormat: Text.PlainText
            wrapMode: Text.WrapAnywhere
            Accessible.role: Accessible.AlertMessage
        }
    }
}
