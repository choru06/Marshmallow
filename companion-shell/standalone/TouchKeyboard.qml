// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic
import "TouchHangul.js" as Hangul

// The lock screen edits its own field: the field owns the text and the
// selection. With appMode there is no field; every key is reported through
// keyPressed for the helper that types into ordinary apps.
Rectangle {
    id: keyboard
    required property var theme
    property TextInput field: null
    property bool appMode: false
    signal accepted()
    signal dismissed()
    signal keyPressed(string key)
    // The layout changed: whoever composes Hangul must finish the syllable.
    signal layoutSwitched()
    property bool korean: false
    property bool shifted: false
    property bool symbols: false
    property int composingAt: -1
    readonly property string letters: symbols
        ? (shifted ? "~`|\\^_=+<>[]{}:;'\"/?!@#$%&*()-.,"
                   : "1234567890!@#$%^&*()-_=+,./?:;")
        : korean ? (shifted ? "ㅃㅉㄸㄲㅆㅛㅕㅑㅒㅖㅁㄴㅇㄹㅎㅗㅓㅏㅣㅋㅌㅊㅍㅠㅜㅡ"
                            : "ㅂㅈㄷㄱㅅㅛㅕㅑㅐㅔㅁㄴㅇㄹㅎㅗㅓㅏㅣㅋㅌㅊㅍㅠㅜㅡ")
                 : (shifted ? "QWERTYUIOPASDFGHJKLZXCVBNM" : "qwertyuiopasdfghjklzxcvbnm")
    readonly property int columns: Math.max(1, Math.min(10, Math.floor((width - 12) / 52)))
    readonly property real unit: Math.max(48, (width - 12) / columns - 4)
    readonly property var keys: {
        const chars = letters.split("");
        if (!symbols && columns === 10) chars.splice(19, 0, "delete");
        else chars.push("delete");
        return chars.concat(["shift", "symbols", "language", "space", "accept"], appMode ? appKeys : [], ["hide"]);
    }
    // Editing and navigation for apps; the lock screen never shows these.
    readonly property var appKeys: ["selectAll", "copy", "paste", "undo", "left", "up", "down", "right", "tab", "escape"]
    readonly property var repeatingKeys: ["delete", "left", "up", "down", "right"]
    implicitHeight: Math.ceil(keys.length / columns) * 52 + 12
    radius: Math.min(theme.radius + 8, 24)
    color: theme.card
    border.color: theme.highContrast ? theme.ink : theme.tint
    border.width: theme.highContrast ? 2 : 1

    function legend(key) {
        switch (key) {
        case "delete": return "지움";
        case "space": return "공백";
        case "accept": return appMode ? "Enter" : "확인";
        case "shift": return symbols ? (shifted ? "1/2" : "2/2") : "⇧";
        case "language": return korean ? "ABC" : "한글";
        case "symbols": return symbols ? (korean ? "한글" : "ABC") : "123";
        case "hide": return "닫기";
        case "selectAll": return "전체";
        case "copy": return "복사";
        case "paste": return "붙여넣기";
        case "undo": return "되돌리기";
        case "left": return "←";
        case "up": return "↑";
        case "down": return "↓";
        case "right": return "→";
        case "tab": return "Tab";
        case "escape": return "Esc";
        default: return key;
        }
    }
    function accessibleName(key) {
        switch (key) {
        case "shift": return symbols ? legend(key) : "Shift";
        case "selectAll": return "전체 선택";
        case "left": return "왼쪽 화살표";
        case "up": return "위쪽 화살표";
        case "down": return "아래쪽 화살표";
        case "right": return "오른쪽 화살표";
        default: return legend(key);
        }
    }

    Connections {
        target: keyboard.field
        function onCursorPositionChanged() { keyboard.composingAt = -1; }
        function onTextChanged() { keyboard.composingAt = -1; }
        function onSelectionStartChanged() { keyboard.composingAt = -1; }
    }

    function activateKey(key) {
        if (!visible || !enabled) return;
        if (!appMode) {
            if (!field || field.readOnly || field.inputMethodComposing) return;
            field.forceActiveFocus();
        }
        if (key === "hide") { dismissed(); return; }
        if (key === "accept" && !appMode) { accepted(); return; }
        if (key === "shift") { shifted = !shifted; return; }
        if (key === "language" || key === "symbols") {
            composingAt = -1;
            shifted = false;
            if (key === "language") korean = !korean;
            symbols = key === "symbols" && !symbols;
            if (appMode) layoutSwitched();
            return;
        }
        if (appMode) {
            // The app owns the text; nothing is edited or kept here.
            keyPressed(key);
            if (!symbols) shifted = false;
            return;
        }
        let begin = field.selectionStart;
        const end = field.selectionEnd;
        const isJamo = korean && !symbols && key.length === 1;
        let insert = key === "delete" ? "" : key === "space" ? " " : key;
        if (begin === end && begin > 0) {
            if (composingAt === begin && (isJamo || key === "delete")) {
                begin--;
                insert = Hangul.edit(field.getText(begin, end), insert);
            } else if (key === "delete") {
                begin--;
                if (begin > 0 && /[\uDC00-\uDFFF]/.test(field.getText(begin, end))) begin--;
            }
        }
        if (field.length - (end - begin) + insert.length > field.maximumLength) return;
        if (end > begin) field.remove(begin, end);
        if (insert && enabled && !field.readOnly) field.insert(begin, insert);
        composingAt = (isJamo || (key === "delete" && insert)) ? field.cursorPosition : -1;
        if (!symbols) shifted = false;
    }

    Flickable {
        id: viewport
        anchors.fill: parent
        anchors.margins: 8
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        contentWidth: width
        contentHeight: grid.height
        interactive: contentHeight > height
        onInteractiveChanged: if (!interactive) contentY = 0
        Grid {
            id: grid
            columns: keyboard.columns
            spacing: 4
            Repeater {
                model: keyboard.keys
                delegate: Button {
                    id: cap
                    required property string modelData
                    objectName: "touchKey-" + modelData
                    width: keyboard.unit
                    height: 48
                    focusPolicy: Qt.NoFocus
                    text: keyboard.legend(modelData)
                    // A held delete or arrow key keeps going, as on a hardware keyboard.
                    autoRepeat: keyboard.appMode && keyboard.repeatingKeys.includes(modelData)
                    Accessible.name: keyboard.accessibleName(modelData)
                    highlighted: (modelData === "shift" && keyboard.shifted) || modelData === "accept"
                    onClicked: keyboard.activateKey(modelData)
                    background: Rectangle {
                        radius: 12
                        color: cap.down ? keyboard.theme.tint : cap.highlighted ? keyboard.theme.berry : keyboard.theme.paper
                        border.color: keyboard.theme.highContrast ? keyboard.theme.ink : keyboard.theme.tint
                    }
                    contentItem: Text {
                        text: cap.text
                        textFormat: Text.PlainText
                        color: cap.highlighted && !cap.down ? keyboard.theme.paper : keyboard.theme.ink
                        font.family: keyboard.theme.fontFamily
                        font.pixelSize: cap.modelData.length === 1 ? 19 : 14
                        // Longer app-key labels shrink to the key instead of spilling over.
                        fontSizeMode: keyboard.appMode ? Text.HorizontalFit : Text.FixedSize
                        minimumPixelSize: 10
                        font.weight: Font.DemiBold
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                }
            }
        }
    }
}
