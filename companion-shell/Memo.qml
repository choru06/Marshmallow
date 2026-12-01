pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls

// One note that stays. Its first line also shows on the desktop card.
Item {
    id: page
    required property var stateModel
    readonly property var theme: stateModel.theme
    implicitHeight: 300

    Rectangle {
        anchors.fill: parent
        radius: 20
        color: page.theme.card
        ScrollView {
            anchors.fill: parent
            anchors.margins: 6
            TextArea {
                id: note
                objectName: "memoText"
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
                Component.onCompleted: forceActiveFocus(Qt.OtherFocusReason)
                // Saved a moment after typing stops, and when the sheet closes.
                onTextChanged: if (text !== page.theme.memo) save.restart()
                function store() {
                    save.stop();
                    if (text !== page.theme.memo) page.theme.setOption("memo", text.slice(0, 2000));
                }
                Component.onDestruction: store()
            }
        }
    }
    Timer { id: save; interval: 700; onTriggered: note.store() }
}
