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
        background: Rectangle {
            radius: 14
            color: tool.theme.card
            border.color: input.activeFocus ? tool.theme.berry : tool.theme.stroke
            border.width: input.activeFocus ? 2 : 1
        }
    }
    TouchButton {
        objectName: "textCountClear"
        theme: tool.theme
        plain: true
        Layout.fillWidth: true
        text: "지우기"
        label: "입력한 글 지우기"
        enabled: input.text.length > 0
        onClicked: { input.clear(); input.forceActiveFocus(); }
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
