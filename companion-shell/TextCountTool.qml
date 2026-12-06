// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "TextTools.js" as TextTools

ToolPage {
    id: tool
    required property var theme
    signal copyRequested(string text)
    readonly property var stats: TextTools.count(input.text)
    // One explicit clear can be undone while this tool is open. No persistence,
    // clipboard reads or history of previous documents.
    property string clearedText: ""
    property int clearedCursor: 0
    readonly property bool canRestore: clearedText.length > 0 && input.text.length === 0

    function forgetCleared() {
        clearedText = "";
        clearedCursor = 0;
    }
    function clearInput() {
        if (!input.text.length || input.inputMethodComposing) return false;
        clearedText = input.text;
        clearedCursor = input.cursorPosition;
        input.clear();
        input.forceActiveFocus(Qt.TabFocusReason);
        return true;
    }
    function restoreInput() {
        if (!canRestore || input.inputMethodComposing) return false;
        const previous = clearedText;
        const cursor = clearedCursor;
        forgetCleared();
        input.text = previous;
        input.cursorPosition = Math.min(cursor, input.length);
        input.forceActiveFocus(Qt.TabFocusReason);
        return true;
    }
    onVisibleChanged: if (!visible) forgetCleared()

    ToolLabel { theme: tool.theme; text: "글 붙여넣기" }
    TextArea {
        id: input
        objectName: "textCountInput"
        Layout.fillWidth: true
        Layout.preferredHeight: Math.max(120, implicitHeight)
        padding: 14
        wrapMode: TextEdit.Wrap
        selectByMouse: true
        // Tab moves to the next control instead of inserting a tab.
        KeyNavigation.priority: KeyNavigation.BeforeItem
        Keys.onTabPressed: event => { nextItemInFocusChain(true).forceActiveFocus(Qt.TabFocusReason); event.accepted = true; }
        Keys.onBacktabPressed: event => { nextItemInFocusChain(false).forceActiveFocus(Qt.BacktabFocusReason); event.accepted = true; }
        placeholderText: "세어 볼 글을 입력하거나 붙여넣으세요"
        color: tool.theme.ink
        placeholderTextColor: tool.theme.secondary
        selectionColor: tool.theme.berry
        selectedTextColor: tool.theme.paper
        font.family: tool.theme.fontFamily
        font.variableAxes: tool.theme.fontAxes(Font.Normal)
        font.pixelSize: tool.theme.typeScale.body
        Accessible.name: "글자 수를 셀 글"
        onTextChanged: if (text.length > 0) tool.forgetCleared()
        background: Rectangle {
            radius: 14
            color: tool.theme.card
            border.color: input.activeFocus ? tool.theme.berry : tool.theme.stroke
            border.width: input.activeFocus ? 2 : 1
        }
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        TouchButton {
            objectName: "textCountClear"
            theme: tool.theme
            plain: true
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            text: "지우기"
            label: "입력한 글 지우기"
            enabled: input.text.length > 0 && !input.inputMethodComposing
            onClicked: tool.clearInput()
        }
        TouchButton {
            objectName: "textCountRestore"
            theme: tool.theme
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            visible: tool.canRestore
            enabled: visible && !input.inputMethodComposing
            text: "되돌리기"
            label: "방금 지운 글 되돌리기"
            onClicked: tool.restoreInput()
        }
    }
    ToolResult {
        objectName: "textCountResult"
        theme: tool.theme
        valid: input.text.length > 0
        value: valid ? tool.stats.characters.toLocaleString(Qt.locale("ko_KR"), "f", 0) + "자" : ""
        copyValue: valid ? String(tool.stats.characters) : ""
        error: "글을 입력하면 글자 수를 셉니다."
        detail: valid ? "공백 제외 " + tool.stats.nonSpace + "자 · 단어 " + tool.stats.words
            + "개 · " + tool.stats.lines + "줄 · " + tool.stats.bytes + "바이트 (UTF-8)" : ""
        onCopyRequested: text => tool.copyRequested(text)
    }
}
