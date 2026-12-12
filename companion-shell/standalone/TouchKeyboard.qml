// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic
import "TouchHangul.js" as Hangul

// Local input only. The receiving field owns the text and the selection.
Rectangle {
    id: keyboard
    required property var theme
    required property TextInput field
    signal accepted()
    signal dismissed()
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
        return chars.concat(["shift", "symbols", "language", "space", "accept", "hide"]);
    }
    implicitHeight: Math.ceil(keys.length / columns) * 52 + 12
    radius: Math.min(theme.radius + 8, 24)
    color: theme.card
    border.color: theme.highContrast ? theme.ink : theme.tint
    border.width: theme.highContrast ? 2 : 1

    function legend(key) {
        switch (key) {
        case "delete": return "지움";
        case "space": return "공백";
        case "accept": return "확인";
        case "shift": return symbols ? (shifted ? "1/2" : "2/2") : "⇧";
        case "language": return korean ? "ABC" : "한글";
        case "symbols": return symbols ? (korean ? "한글" : "ABC") : "123";
        case "hide": return "닫기";
        default: return key;
        }
    }

    Connections {
        target: keyboard.field
        function onCursorPositionChanged() { keyboard.composingAt = -1; }
        function onTextChanged() { keyboard.composingAt = -1; }
        function onSelectionStartChanged() { keyboard.composingAt = -1; }
    }

    function activateKey(key) {
        if (!visible || !enabled || !field || field.readOnly || field.inputMethodComposing) return;
        field.forceActiveFocus();
        if (key === "hide") { dismissed(); return; }
        if (key === "accept") { accepted(); return; }
        if (key === "shift") { shifted = !shifted; return; }
        if (key === "language" || key === "symbols") {
            composingAt = -1;
            shifted = false;
            if (key === "language") korean = !korean;
            symbols = key === "symbols" && !symbols;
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
                    Accessible.name: modelData === "shift" && !keyboard.symbols ? "Shift" : text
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
                        font.weight: Font.DemiBold
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                }
            }
        }
    }
}
