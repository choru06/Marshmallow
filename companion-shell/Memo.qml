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
    readonly property bool writable: theme.settingsWritable !== false
    // The latest committed input lives in Config before the debounce, not
    // just after a failed write. An older completion must not replace it.
    readonly property bool draftKept: typeof theme.memoDraft === "string"
    readonly property string displayText: draftKept ? theme.memoDraft : theme.memo
    readonly property string requestedMemo: theme.queuedOptions?.memo ?? theme.pendingOptions?.memo ?? theme.memo
    readonly property bool retryPending: saveFailed && theme.optionsSaving === true
        && !!note && requestedMemo === note.text && requestedMemo !== theme.memo
    readonly property bool canRetry: saveFailed && writable && !closing && !!note
        && !note.inputMethodComposing && theme.optionsSaving !== true
    function retrySave(fromKeyboard) {
        if (!canRetry) return false;
        if (fromKeyboard) note.forceActiveFocus(Qt.TabFocusReason);
        note.store(false);
        return true;
    }
    function keepDraft(value) {
        if ("memoDraft" in theme) {
            const next = value === theme.memo && value === requestedMemo ? null : value;
            if (theme.memoDraft !== next) theme.memoDraft = next;
        }
    }
    // Set once the sheet starts closing; the text then stops following the
    // saved memo so a hand-merged syllable is never shown or saved twice.
    property bool closing: false
    MotionStyle { id: motion; theme: page.theme; channel: "controls" }
    Connections {
        target: page.theme
        ignoreUnknownSignals: true
        function onOptionsSaveFailed() {
            // Config already preserves the latest draft. An unrelated
            // appearance failure must not replace it or flag a saved memo.
            page.saveFailed = note.text !== page.theme.memo || page.draftKept;
        }
        // Only acknowledgement of this text can clear a memo error.
        function onOptionsSaved(snapshot) {
            if (snapshot.memo === note.text && page.requestedMemo === note.text)
                page.saveFailed = false;
        }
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
                        value: page.displayText
                        when: !page.closing
                        restoreMode: Binding.RestoreNone
                    }
                    placeholderText: "메모"
                    // A settings file this shell may not write: nothing typed could be kept.
                    readOnly: !page.writable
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
                    Component.onCompleted: {
                        forceActiveFocus(Qt.OtherFocusReason);
                        // An unsaved draft from before is saved again right away.
                        if (page.draftKept && page.writable) save.restart();
                    }
                    // Saved a moment after typing stops, and when the sheet closes.
                    onTextChanged: rememberInput()
                    onInputMethodComposingChanged: if (!inputMethodComposing) rememberInput()
                    function rememberInput() {
                        if (trimming || inputMethodComposing || page.closing) return;
                        limitText();
                        // A binding update from another editor or a committed
                        // snapshot is not a new local edit.
                        if (text !== page.displayText) page.keepDraft(text);
                        if (text !== page.requestedMemo) save.restart();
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
                        if (closing && page.closing) return;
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
                        page.keepDraft(value);
                        // Comparing with the durable memo alone would skip a
                        // revert while an older value is still in the queue.
                        if (value === page.requestedMemo) {
                            if (value === page.theme.memo) page.saveFailed = false;
                            return;
                        }
                        if (!page.writable || !page.theme.setOption("memo", value)) {
                            // Refused (unwritable settings file): say so, keep the text.
                            page.saveFailed = true;
                        }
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
                text: !page.writable ? "설정 파일을 읽지 못한 상태라 메모를 저장할 수 없습니다. 모양 설정의 ‘설정 파일 복구’를 먼저 진행하세요."
                    : page.retryPending ? "저장 중…"
                    : page.saveFailed ? "메모를 저장하지 못했습니다. 쓴 내용은 남겨 두었습니다. 저장 공간과 쓰기 권한을 확인한 뒤 다시 저장하세요."
                    : save.running || page.requestedMemo !== page.theme.memo ? "저장 중…"
                    : note.text !== "" && note.text === page.theme.memo ? "저장됨" : ""
                readonly property bool alert: !page.writable || (page.saveFailed && !page.retryPending)
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                color: alert ? page.theme.berry : page.theme.secondary
                Behavior on color { enabled: motion.enabled; ColorAnimation { duration: motion.duration("fade") } }
                Accessible.role: alert ? Accessible.AlertMessage : Accessible.StaticText
                font.family: page.theme.fontFamily
                font.variableAxes: page.theme.fontAxes(Font.Normal)
                font.pixelSize: page.theme.typeScale.caption
            }
            Text {
                objectName: "memoCount"
                visible: note.text.length >= note.limit - 200
                text: note.text.length + " / " + note.limit
                color: note.text.length >= note.limit ? page.theme.berry : page.theme.secondary
                Behavior on color { enabled: motion.enabled; ColorAnimation { duration: motion.duration("fade") } }
                font.family: page.theme.fontFamily
                font.variableAxes: page.theme.fontAxes(Font.Normal)
                font.pixelSize: page.theme.typeScale.caption
            }
        }
        // Only mount the action while a retry is relevant, preserving the
        // compact memo's editing area during ordinary automatic saves.
        Loader {
            Layout.fillWidth: true
            active: page.saveFailed && page.writable
            visible: active
            sourceComponent: TouchButton {
                objectName: "memoRetrySave"
                theme: page.theme
                baseHeight: 48
                accent: enabled
                enabled: page.canRetry
                text: page.retryPending ? "저장 중…" : "다시 저장"
                label: "보관한 메모 다시 저장"
                onClicked: page.retrySave(activeFocus)
            }
        }
    }
    Timer { id: save; interval: 700; onTriggered: note.store() }
}
