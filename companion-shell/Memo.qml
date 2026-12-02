pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// One note that stays. Its first line also shows on the desktop card.
Item {
    id: page
    required property var stateModel
    readonly property var theme: stateModel.theme
    implicitHeight: 300

    ColumnLayout {
        anchors.fill: parent
        spacing: 10
        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            radius: 20
            color: page.theme.card
            ScrollView {
                anchors.fill: parent
                anchors.margins: 6
                TextArea {
                    id: note
                    objectName: "memoText"
                    readonly property int limit: 2000
                    property bool trimming: false
                    text: page.theme.memo
                    placeholderText: "여기에 적어 두세요. 첫 줄은 바탕 화면 카드에도 보입니다."
                    placeholderTextColor: page.theme.secondary
                    wrapMode: TextEdit.Wrap
                    textFormat: TextEdit.PlainText
                    selectByMouse: true
                    color: page.theme.ink
                    selectionColor: page.theme.tint
                    selectedTextColor: page.theme.ink
                    font.family: page.theme.fontFamily
                    font.variableAxes: page.theme.fontAxes(Font.Normal)
                    font.pixelSize: page.theme.typeScale.body
                    leftPadding: 12
                    rightPadding: 12
                    topPadding: 10
                    bottomPadding: 10
                    background: null
                    Accessible.name: "메모"
                    Accessible.description: "최대 2000자. 입력을 멈추면 자동으로 저장합니다."
                    Component.onCompleted: forceActiveFocus(Qt.OtherFocusReason)
                    // Saved a moment after typing stops, and when the sheet closes.
                    onTextChanged: {
                        if (trimming || inputMethodComposing) return;
                        limitText();
                        if (text !== page.theme.memo) save.restart();
                    }
                    onInputMethodComposingChanged: if (!inputMethodComposing) {
                        limitText();
                        if (text !== page.theme.memo) save.restart();
                    }
                    function limitText() {
                        if (text.length <= limit) return;
                        let end = limit;
                        // Do not leave half of an emoji at the persisted UTF-16 boundary.
                        const last = text.charCodeAt(end - 1);
                        if (last >= 0xd800 && last <= 0xdbff) end--;
                        trimming = true;
                        remove(end, text.length);
                        trimming = false;
                    }
                    function store(closing) {
                        save.stop();
                        // Preedit is separate from TextArea.text. On close, preserve the
                        // committed text even when a new Korean syllable is still composing.
                        if (inputMethodComposing && !closing) return;
                        if (!inputMethodComposing) limitText();
                        if (text !== page.theme.memo) page.theme.setOption("memo", text);
                    }
                    Component.onDestruction: store(true)
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            Layout.leftMargin: 4
            Layout.rightMargin: 4
            spacing: 12
            Text {
                Layout.fillWidth: true
                text: page.theme.settingsMessage || (note.text.length >= note.limit
                    ? "메모는 최대 2000자까지 저장합니다." : "입력을 멈추면 자동으로 저장합니다.")
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                color: page.theme.secondary
                font.family: page.theme.fontFamily
                font.variableAxes: page.theme.fontAxes(Font.Normal)
                font.pixelSize: page.theme.typeScale.caption
            }
            Text {
                text: note.text.length + " / " + note.limit
                color: note.text.length >= note.limit ? page.theme.berry : page.theme.secondary
                font.family: page.theme.fontFamily
                font.variableAxes: page.theme.fontAxes(Font.Normal)
                font.pixelSize: page.theme.typeScale.caption
            }
        }
    }
    Timer { id: save; interval: 700; onTriggered: note.store() }
}
