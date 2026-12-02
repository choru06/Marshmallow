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
    property bool saveFailed: false
    // Set once the sheet starts closing; the text then stops following the
    // saved memo so a hand-merged syllable is never shown or saved twice.
    property bool closing: false
    Connections {
        target: page.theme
        ignoreUnknownSignals: true
        function onOptionsSaveFailed() { page.saveFailed = true; }
        function onOptionsSaved(snapshot) { page.saveFailed = false; }
    }
    Connections {
        target: page.stateModel
        ignoreUnknownSignals: true
        // Closing starts here, while the text area still has the keyboard:
        // the syllable being composed is handed over before the sheet goes.
        function onPageChanged() {
            if (page.stateModel.page !== "memo") note.store(true);
            else page.closing = false;
        }
    }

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
                    Binding on text {
                        value: page.theme.memo
                        when: !page.closing
                        restoreMode: Binding.RestoreNone
                    }
                    placeholderText: "메모"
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
                    Accessible.description: "최대 2000자. 자동으로 저장합니다."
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
                    function limited(value) {
                        if (value.length <= limit) return value;
                        let end = limit;
                        const last = value.charCodeAt(end - 1);
                        if (last >= 0xd800 && last <= 0xdbff) end--;
                        return value.slice(0, end);
                    }
                    // The committed text with the syllable still being composed
                    // (pre-edit) put in at the cursor, where it is shown.
                    function composedText() {
                        if (!inputMethodComposing || preeditText === "") return text;
                        const at = Math.max(0, Math.min(cursorPosition, text.length));
                        return text.slice(0, at) + preeditText + text.slice(at);
                    }
                    function commitComposition() {
                        // Input methods (fcitx5, ibus, Wayland text-input) commit
                        // the pre-edit into the focused field when asked to.
                        if (inputMethodComposing && activeFocus) Qt.inputMethod.commit();
                    }
                    // The window losing the keyboard ends composing, too.
                    readonly property bool windowActive: Window.active
                    onWindowActiveChanged: if (!windowActive) commitComposition()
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
                        if (closing) commitComposition();
                        // Pre-edit is separate from TextArea.text. While typing, wait
                        // for the syllable; on close, keep it: the input method may
                        // not commit to a sheet that is going away.
                        if (inputMethodComposing && !closing) return;
                        let value = text;
                        if (inputMethodComposing) {
                            // Only the first closing save merges by hand.
                            if (page.closing) return;
                            value = limited(composedText());
                        } else {
                            limitText();
                            value = text;
                        }
                        if (closing) page.closing = true;
                        if (value !== page.theme.memo) page.theme.setOption("memo", value);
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
                objectName: "memoStatus"
                Layout.fillWidth: true
                // Real save state only; another page's settings message never shows here.
                text: page.saveFailed ? (page.theme.settingsMessage || "메모를 저장하지 못했습니다.")
                    : save.running || page.theme.optionsSaving === true ? "저장 중…"
                    : note.text !== "" && note.text === page.theme.memo ? "저장됨" : ""
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                color: page.theme.secondary
                font.family: page.theme.fontFamily
                font.variableAxes: page.theme.fontAxes(Font.Normal)
                font.pixelSize: page.theme.typeScale.caption
            }
            Text {
                objectName: "memoCount"
                visible: note.text.length >= note.limit - 200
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
