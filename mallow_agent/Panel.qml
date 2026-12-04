import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ApplicationWindow {
    id: window
    width: 520
    height: 750
    minimumWidth: 320
    minimumHeight: 440
    visible: true
    title: "말로 · AI 미리보기"
    color: "#f7edf2"
    readonly property color ink: "#594450"
    readonly property color muted: "#775968"
    readonly property color paper: "#fff9fc"
    readonly property color accent: "#a65c7c"
    readonly property var fieldNames: ({
        material: "재질", colorMode: "색상 모드", customAccent: "강조색",
        customTint: "바탕색", surfaceRoundness: "모서리", glossStrength: "광택",
        opacityPercent: "불투명도"
    })

    ScrollView {
        id: scroll
        anchors.fill: parent
        anchors.margins: 16
        contentWidth: availableWidth
        clip: true
        ColumnLayout {
            width: scroll.availableWidth
            spacing: 12
            RowLayout {
                Layout.fillWidth: true
                Rectangle {
                    implicitWidth: 52
                    implicitHeight: 52
                    radius: 19
                    color: "#eed0df"
                    Text {
                        anchors.centerIn: parent
                        text: "•ᴗ•"
                        font.pixelSize: 23
                        color: window.ink
                    }
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 2
                    Label {
                        text: "말로"
                        color: window.ink
                        font.pixelSize: 25
                        font.bold: true
                    }
                    Label {
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        text: "마시멜로 AI · 실험용"
                        color: window.muted
                    }
                }
            }
            Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                text: "이 창은 가상 테마만 변경합니다. 실제 데스크톱과 개인 설정은 건드리지 않습니다."
                color: window.muted
            }
            ComboBox {
                id: provider
                Layout.fillWidth: true
                implicitHeight: 48
                model: ["오프라인 데모", "OpenAI API"]
                enabled: !assistant.ready && !assistant.busy
                Accessible.name: "AI 연결 방식"
            }
            TextField {
                id: modelId
                Layout.fillWidth: true
                implicitHeight: 48
                placeholderText: "OpenAI 모델 ID"
                maximumLength: 128
                visible: provider.currentIndex === 1
                enabled: !assistant.ready && !assistant.busy
                Accessible.name: "OpenAI 모델 ID"
            }
            Label {
                Layout.fillWidth: true
                visible: provider.currentIndex === 1
                wrapMode: Text.WordWrap
                text: "API 키는 Secret Service에서 읽습니다. 전송하면 요청과 가상 테마가 OpenAI에 전달되며 API 비용이 발생할 수 있습니다."
                color: window.muted
            }
            Button {
                Layout.fillWidth: true
                implicitHeight: 48
                text: assistant.busy ? "취소 및 연결 종료" : assistant.ready ? "연결 종료" : "연결"
                onClicked: {
                    if (assistant.busy || assistant.ready) assistant.cancel();
                    else assistant.connectSession(provider.currentIndex === 0 ? "mock" : "openai", modelId.text.trim());
                }
            }
            Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                text: assistant.status
                color: window.ink
            }
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: 120
                radius: 22
                color: assistant.theme.colorMode === "custom" ? assistant.theme.customTint : "#f1dce5"
                border.color: "#b98ea3"
                Column {
                    anchors.centerIn: parent
                    spacing: 6
                    Rectangle {
                        anchors.horizontalCenter: parent.horizontalCenter
                        width: Math.min(180, parent.parent.width - 30)
                        height: 40
                        radius: Math.min(20, (assistant.theme.surfaceRoundness || 24) / 2)
                        color: assistant.theme.colorMode === "custom" || assistant.theme.colorMode === "accent"
                               ? assistant.theme.customAccent : "#a65c7c"
                    }
                    Label {
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: "가상 색상 · 모서리 견본"
                        color: "#30242b"
                        background: Rectangle { color: "#fff9fc"; radius: 6 }
                        padding: 5
                    }
                }
            }
            TextArea {
                id: prompt
                Layout.fillWidth: true
                Layout.preferredHeight: 92
                enabled: assistant.ready && !assistant.busy && !assistant.hasProposal
                placeholderText: "라벤더처럼 꾸며줘"
                wrapMode: TextEdit.Wrap
                textFormat: TextEdit.PlainText
                Accessible.name: "말로에게 요청"
            }
            Button {
                Layout.fillWidth: true
                implicitHeight: 48
                text: "보내기"
                enabled: assistant.ready && !assistant.busy && !assistant.hasProposal
                         && prompt.text.trim().length > 0 && prompt.text.length <= 4096
                onClicked: {
                    assistant.send(prompt.text);
                    prompt.clear();
                }
            }
            Label {
                Layout.fillWidth: true
                visible: assistant.reply.length > 0
                text: assistant.reply
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                color: window.ink
                padding: 12
                background: Rectangle { color: window.paper; radius: 16 }
            }
            ColumnLayout {
                Layout.fillWidth: true
                visible: assistant.hasProposal
                spacing: 6
                Label {
                    Layout.fillWidth: true
                    text: "변경할 가상 설정"
                    font.bold: true
                    color: window.ink
                }
                Repeater {
                    model: Object.keys(assistant.diff)
                    delegate: Label {
                        required property string modelData
                        Layout.fillWidth: true
                        padding: 8
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap
                        text: {
                            const item = assistant.diff[modelData];
                            return item ? (window.fieldNames[modelData] || modelData) + ": "
                                          + String(item.before) + " → " + String(item.after) : "";
                        }
                        color: window.ink
                        background: Rectangle { color: window.paper; radius: 10 }
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    Button {
                        Layout.fillWidth: true
                        implicitHeight: 48
                        text: "거절"
                        enabled: !assistant.busy
                        onClicked: assistant.reject()
                    }
                    Button {
                        Layout.fillWidth: true
                        implicitHeight: 48
                        text: "가상 적용"
                        enabled: !assistant.busy
                        onClicked: assistant.accept()
                    }
                }
            }
            Button {
                Layout.fillWidth: true
                implicitHeight: 48
                text: "가상 테마 되돌리기"
                enabled: assistant.canUndo
                onClicked: assistant.undo()
            }
        }
    }
}
