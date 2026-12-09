// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import "TextTools.js" as TextTools

ToolPage {
    id: tool
    required property var theme
    signal copyRequested(string text)
    readonly property var stats: TextTools.count(input.text)
    // TextEdit's selectedText may represent paragraph breaks differently
    // from its plain text. Count the same string and UTF-16 offsets as the
    // whole-document result, without modifying the document.
    readonly property string selectedRange: input.inputMethodComposing ? ""
        : input.text.substring(input.selectionStart, input.selectionEnd)
    readonly property bool hasSelection: selectedRange.length > 0
    readonly property var selectionStats: TextTools.count(selectedRange)

    function statsDetail(stats) {
        return "공백 제외 " + stats.nonSpace + "자 · 단어 " + stats.words
            + "개 · " + stats.lines + "줄 · " + stats.bytes + "바이트 (UTF-8)";
    }
    // One explicit clear can be undone while this tool is open. No persistence,
    // clipboard reads or history of previous documents.
    property string clearedText: ""
    property int clearedCursor: 0
    readonly property bool canRestore: clearedText.length > 0 && input.text.length === 0
    readonly property bool actionAvailable: visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    property double actionGeneration: 0
    function actionIntent() { return actionGeneration; }
    function actionCurrent(expected) {
        return actionAvailable && !input.inputMethodComposing
            && (expected === undefined || expected === actionGeneration);
    }
    onActionAvailableChanged: if (!actionAvailable) invalidateTransform()

    function forgetCleared() {
        clearedText = "";
        clearedCursor = 0;
    }
    function clearInput(expected) {
        if (!actionCurrent(expected) || !input.text.length) return false;
        clearedText = input.text;
        clearedCursor = input.cursorPosition;
        input.clear();
        input.forceActiveFocus(Qt.TabFocusReason);
        return true;
    }
    function restoreInput(expected) {
        if (!actionCurrent(expected) || !canRestore) return false;
        const previous = clearedText;
        const cursor = clearedCursor;
        forgetCleared();
        input.text = previous;
        input.cursorPosition = Math.min(cursor, input.length);
        input.forceActiveFocus(Qt.TabFocusReason);
        return true;
    }
    property var transformResult: null
    readonly property string transformPreview: transformResult === null ? "" : TextTools.previewText(transformResult)
    property string transformMessage: ""
    readonly property string transformSource: hasSelection ? selectedRange : input.text
    readonly property string transformMode: transformChoice ? (transformChoice.currentValue || "") : ""
    readonly property bool canTransform: actionAvailable && !input.inputMethodComposing
        && transformSource.length > 0 && transformSource.length <= TextTools.transformLimit
    readonly property bool canCopyTransform: canTransform && transformResult !== null && transformResult.length > 0
    onTransformSourceChanged: invalidateTransform()
    onTransformModeChanged: invalidateTransform()
    onHasSelectionChanged: invalidateTransform()
    onCanTransformChanged: if (!canTransform) invalidateTransform()
    onVisibleChanged: if (!visible) { forgetCleared(); invalidateTransform(); }
    onEnabledChanged: if (!enabled) invalidateTransform()

    function invalidateTransform() {
        actionGeneration += 1;
        transformResult = null;
        transformMessage = "";
    }
    function previewTransform(expected) {
        if (!actionCurrent(expected) || !canTransform) return false;
        invalidateTransform();
        const value = TextTools.transform(transformSource, transformMode);
        if (value === null) {
            transformMessage = qsTr("변환 결과가 최대 길이를 넘었거나 변환을 지원하지 않습니다.");
            return false;
        }
        transformResult = value;
        return true;
    }
    function copyTransform(expected) {
        if (!actionCurrent(expected) || !canCopyTransform) return false;
        Quickshell.clipboardText = transformResult;
        transformMessage = qsTr("변환 결과 전체를 복사했습니다.");
        return true;
    }

    ToolLabel { theme: tool.theme; text: "글 붙여넣기" }
    TextArea {
        id: input
        objectName: "textCountInput"
        Layout.fillWidth: true
        Layout.preferredHeight: Math.max(120, implicitHeight)
        padding: 14
        wrapMode: TextEdit.Wrap
        textFormat: TextEdit.PlainText
        selectByMouse: true
        persistentSelection: true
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
        onTextChanged: {
            if (text.length > 0) tool.forgetCleared();
            tool.invalidateTransform();
        }
        onSelectionStartChanged: tool.invalidateTransform()
        onSelectionEndChanged: tool.invalidateTransform()
        onInputMethodComposingChanged: tool.invalidateTransform()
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
            enabled: tool.actionAvailable && input.text.length > 0 && !input.inputMethodComposing
            property var pressedIntent: undefined
            onPressed: pressedIntent = tool.actionIntent()
            onCanceled: pressedIntent = undefined
            onClicked: {
                const expected = pressedIntent === undefined ? tool.actionIntent() : pressedIntent;
                pressedIntent = undefined;
                tool.clearInput(expected);
            }
        }
        TouchButton {
            objectName: "textCountRestore"
            theme: tool.theme
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            visible: tool.canRestore
            enabled: tool.actionAvailable && visible && !input.inputMethodComposing
            text: "되돌리기"
            label: "방금 지운 글 되돌리기"
            property var pressedIntent: undefined
            onPressed: pressedIntent = tool.actionIntent()
            onCanceled: pressedIntent = undefined
            onClicked: {
                const expected = pressedIntent === undefined ? tool.actionIntent() : pressedIntent;
                pressedIntent = undefined;
                tool.restoreInput(expected);
            }
        }
    }
    ToolLabel {
        theme: tool.theme
        visible: tool.hasSelection
        text: "전체 글"
        Accessible.role: Accessible.Heading
    }
    ToolResult {
        objectName: "textCountResult"
        theme: tool.theme
        valid: input.text.length > 0
        value: valid ? tool.stats.characters.toLocaleString(Qt.locale("ko_KR"), "f", 0) + "자" : ""
        copyValue: valid ? String(tool.stats.characters) : ""
        error: "글을 입력하면 글자 수를 셉니다."
        detail: valid ? tool.statsDetail(tool.stats) : ""
        onCopyRequested: text => tool.copyRequested(text)
    }
    ToolLabel {
        theme: tool.theme
        visible: tool.hasSelection
        text: "선택한 글"
        Accessible.role: Accessible.Heading
    }
    ToolResult {
        objectName: "textSelectionResult"
        theme: tool.theme
        visible: tool.hasSelection
        valid: tool.hasSelection
        value: valid ? tool.selectionStats.characters.toLocaleString(Qt.locale("ko_KR"), "f", 0) + "자" : ""
        copyValue: valid ? String(tool.selectionStats.characters) : ""
        detail: valid ? tool.statsDetail(tool.selectionStats) : ""
        Accessible.name: "선택한 글의 통계"
        onCopyRequested: text => tool.copyRequested(text)
    }
    ToolLabel {
        theme: tool.theme
        heading: true
        text: qsTr("텍스트 정리")
    }
    ToolLabel {
        theme: tool.theme
        text: qsTr("원문은 바꾸지 않습니다. 변환할 종류를 고르고 결과를 확인한 뒤 복사하세요.")
    }
    ToolChoice {
        id: transformChoice
        objectName: "textTransformMode"
        theme: tool.theme
        label: qsTr("텍스트 변환 종류")
        model: [
            {id:"upper",label:qsTr("대문자로")},
            {id:"lower",label:qsTr("소문자로")},
            {id:"trim-lines",label:qsTr("줄 앞뒤 공백 제거")},
            {id:"remove-empty",label:qsTr("빈 줄 제거")},
            {id:"unique-lines",label:qsTr("같은 줄 중복 제거")},
            {id:"sort-lines",label:qsTr("줄 정렬 (코드 순서)")},
            {id:"lf",label:qsTr("줄바꿈 LF로 통일")},
            {id:"nfc",label:qsTr("유니코드 NFC 정규화")},
            {id:"sort-natural",label:qsTr("줄 정렬 (숫자 자연순)")}
        ]
    }
    ToolLabel {
        theme: tool.theme
        text: (tool.hasSelection ? qsTr("대상: 선택한 글") : qsTr("대상: 전체 글"))
            + (tool.transformSource.length > TextTools.transformLimit ? qsTr(" · 최대 100,000 UTF-16 단위 초과") : "")
    }
    ToolLabel {
        theme: tool.theme
        visible: ["trim-lines","remove-empty","unique-lines","sort-lines","sort-natural"].includes(tool.transformMode)
        text: tool.transformMode === "sort-natural"
            ? qsTr("줄바꿈은 LF로 통일합니다. 숫자는 크기순, 나머지는 대소문자 구분 없이 정렬하며 줄의 원문은 유지합니다.")
            : qsTr("줄바꿈은 LF로 통일합니다. 중복 제거는 글자가 정확히 같은 줄만 대상으로 합니다.")
    }
    TouchButton {
        objectName: "textTransformPreview"
        theme: tool.theme
        Layout.fillWidth: true
        text: qsTr("변환 미리보기")
        enabled: tool.canTransform
        disabledReason: qsTr("입력이 없거나 조합 중이거나 최대 길이를 넘었습니다.")
        property var pressedIntent: undefined
        onPressed: pressedIntent = tool.actionIntent()
        onCanceled: pressedIntent = undefined
        onClicked: {
            const expected = pressedIntent === undefined ? tool.actionIntent() : pressedIntent;
            pressedIntent = undefined;
            tool.previewTransform(expected);
        }
    }
    ToolLabel {
        theme: tool.theme
        heading: true
        visible: tool.transformResult !== null
        text: qsTr("변환 결과")
    }
    ToolLabel {
        objectName: "textTransformResult"
        theme: tool.theme
        visible: tool.transformResult !== null
        wrapMode: Text.WrapAnywhere
        text: tool.transformPreview
    }
    ToolLabel {
        theme: tool.theme
        visible: tool.transformResult === ""
        text: qsTr("변환 결과가 비어 있습니다.")
    }
    ToolLabel {
        theme: tool.theme
        visible: tool.transformResult !== null && tool.transformPreview.length < tool.transformResult.length
        text: qsTr("앞부분만 표시합니다. 복사하면 변환 결과 전체를 복사합니다.")
    }
    TouchButton {
        objectName: "textTransformCopy"
        theme: tool.theme
        Layout.fillWidth: true
        plain: true
        enabled: tool.canCopyTransform
        text: qsTr("변환 결과 복사")
        property var pressedIntent: undefined
        onPressed: pressedIntent = tool.actionIntent()
        onCanceled: pressedIntent = undefined
        onClicked: {
            const expected = pressedIntent === undefined ? tool.actionIntent() : pressedIntent;
            pressedIntent = undefined;
            tool.copyTransform(expected);
        }
    }
    ToolLabel {
        theme: tool.theme
        visible: tool.transformMessage !== ""
        text: tool.transformMessage
        Accessible.role: Accessible.AlertMessage
    }
}
