import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

ApplicationWindow {
    id: window
    width: 520
    height: 750
    minimumWidth: 320
    minimumHeight: 440
    visible: true
    title: "말로 · AI 미리보기"
    readonly property var theme: panelThemeHost.theme
    color: theme.window
    background: MallowMaterialSurface {
        theme: window.theme
        material: theme.panelMaterial || "milk"
        color: theme.window
        radius: 0
        effectOpacity: theme.panelFxOpacity || 0
        readonly property bool mallowBackdrop: true
    }
    font.family: theme.fontFamily
    font.pixelSize: theme.body
    readonly property color ink: theme.ink
    readonly property color muted: theme.muted
    readonly property color paper: theme.view
    readonly property color accent: theme.accent
    palette.window: theme.window
    palette.windowText: theme.ink
    palette.base: theme.view
    palette.text: theme.ink
    palette.button: theme.card
    palette.buttonText: theme.ink
    palette.highlight: theme.accent
    palette.highlightedText: theme.onAccent
    readonly property var fieldNames: ({
        material: "재질", colorMode: "색상 모드", customAccent: "강조색",
        customTint: "바탕색", surfaceRoundness: "모서리", glossStrength: "광택",
        opacityPercent: "불투명도"
    })
    readonly property bool canSend: assistant.ready && !assistant.busy && !assistant.hasProposal
                                    && prompt.text.trim().length > 0 && prompt.text.length <= 4096
    property string commandCopyStatus: ""

    // The prompt is cleared only by onReplySucceeded, so failures keep it.
    function submit() {
        if (canSend) assistant.send(prompt.text)
    }

    Connections {
        target: assistant
        function onReplySucceeded() { prompt.clear() }
    }
    Shortcut {
        sequences: ["Ctrl+Return", "Ctrl+Enter"]
        // Do not send while the input method still holds uncommitted text.
        onActivated: if (!prompt.inputMethodComposing) window.submit()
    }
    Timer {
        id: commandCopyTimer
        interval: 2000
        onTriggered: window.commandCopyStatus = ""
    }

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
                    visible: assistant.mascotStyle === "classic"
                    implicitWidth: 52
                    implicitHeight: 52
                    radius: 19
                    color: window.theme.tint
                    Text {
                        anchors.centerIn: parent
                        text: "•ᴗ•"
                        font.pixelSize: 23
                        color: window.ink
                    }
                }
                AssistantMascot {
                    objectName: "sdMascot"
                    visible: assistant.mascotStyle === "sd"
                    theme: window.theme
                    followTheme: assistant.mascotColorMode === "theme"
                    Layout.preferredWidth: 112
                    Layout.preferredHeight: 122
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
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                ComboBox {
                    objectName: "mascotStyleSelector"
                    Layout.fillWidth: true
                    implicitHeight: 48
                    model: ["기본 말로", "SD 말로"]
                    currentIndex: assistant.mascotStyle === "sd" ? 1 : 0
                    Accessible.name: "말로 디자인"
                    onActivated: assistant.setMascotStyle(currentIndex === 1 ? "sd" : "classic")
                }
                ComboBox {
                    objectName: "mascotColorSelector"
                    Layout.fillWidth: true
                    implicitHeight: 48
                    visible: assistant.mascotStyle === "sd"
                    model: ["테마 따라가기", "기본 색상"]
                    currentIndex: assistant.mascotColorMode === "default" ? 1 : 0
                    Accessible.name: "말로 색상"
                    onActivated: assistant.setMascotColorMode(currentIndex === 1 ? "default" : "theme")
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
            MallowField {
                theme: window.theme
                id: modelId
                objectName: "modelId"
                // Initial value only; later typing belongs to the user.
                Component.onCompleted: text = assistant.lastModel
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
            MallowButton {
                theme: window.theme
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
            ColumnLayout {
                objectName: "credentialHelp"
                Layout.fillWidth: true
                visible: assistant.needsCredential
                spacing: 6
                Label {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    text: "터미널에서 아래 명령을 실행하고 비밀 입력 프롬프트에 API 키를 붙여 넣은 뒤 다시 보내세요. secret-tool이 없다면 libsecret과 Secret Service(KWallet, GNOME Keyring 등)가 필요합니다."
                    color: window.ink
                }
                MallowTextArea {
                    theme: window.theme
                    objectName: "storeCommand"
                    Layout.fillWidth: true
                    readOnly: true
                    selectByMouse: true
                    text: assistant.storeCommand
                    textFormat: TextEdit.PlainText
                    wrapMode: TextEdit.Wrap
                    font.family: "monospace"
                    color: window.ink
                    padding: 12
                    background: Rectangle { color: window.paper; radius: window.theme.radius }
                    Accessible.name: "API 키 등록 명령"
                }
                MallowButton {
                    theme: window.theme
                    objectName: "copyStoreCommand"
                    Layout.fillWidth: true
                    implicitHeight: 48
                    text: "명령 복사"
                    onClicked: {
                        window.commandCopyStatus = assistant.copyStoreCommand() ? "복사했습니다" : "복사하지 못했습니다"
                        commandCopyTimer.restart()
                    }
                }
                Label {
                    objectName: "commandCopyStatus"
                    Layout.fillWidth: true
                    visible: text.length > 0
                    text: window.commandCopyStatus
                    color: window.muted
                }
            }
            GridLayout {
                Layout.fillWidth: true
                columns: assistant.hasProposal && scroll.availableWidth >= 400 ? 2 : 1
                rowSpacing: 8
                columnSpacing: 8
                ThemeSwatch {
                    baseTheme: window.theme
                    Layout.fillWidth: true
                    caption: "현재 가상 테마"
                    theme: assistant.theme
                }
                ThemeSwatch {
                    baseTheme: window.theme
                    Layout.fillWidth: true
                    visible: assistant.hasProposal
                    caption: "제안 미리보기"
                    theme: assistant.candidate
                }
            }
            MallowTextArea {
                theme: window.theme
                id: prompt
                objectName: "prompt"
                Layout.fillWidth: true
                Layout.preferredHeight: 92
                enabled: assistant.ready && !assistant.busy && !assistant.hasProposal
                placeholderText: "라벤더처럼 꾸며줘"
                wrapMode: TextEdit.Wrap
                textFormat: TextEdit.PlainText
                Accessible.name: "말로에게 요청"
            }
            MallowButton {
                theme: window.theme
                objectName: "send"
                Layout.fillWidth: true
                implicitHeight: 48
                text: "보내기 (Ctrl+Enter)"
                enabled: window.canSend
                onClicked: window.submit()
            }
            Label {
                Layout.fillWidth: true
                visible: assistant.reply.length > 0
                text: assistant.reply
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                color: window.ink
                padding: 12
                background: Rectangle { color: window.paper; radius: window.theme.radius }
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
                        background: Rectangle { color: window.paper; radius: window.theme.radius }
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    MallowButton {
                        theme: window.theme
                        Layout.fillWidth: true
                        implicitHeight: 48
                        text: "거절"
                        enabled: !assistant.busy
                        onClicked: assistant.reject()
                    }
                    MallowButton {
                        theme: window.theme
                        Layout.fillWidth: true
                        implicitHeight: 48
                        text: "가상 적용"
                        enabled: !assistant.busy
                        onClicked: assistant.accept()
                    }
                }
            }
            MallowButton {
                theme: window.theme
                Layout.fillWidth: true
                implicitHeight: 48
                text: "가상 테마 되돌리기"
                enabled: assistant.canUndo
                onClicked: assistant.undo()
            }
        }
    }
}
