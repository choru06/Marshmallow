import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0
import "CalculatorFormat.js" as CalculatorFormat

MallowWindow {
    id: root
    title: qsTr("마시멜로 계산기")
    width: 390
    height: 620
    readonly property string answer: host.calculator.answer
    readonly property string errorText: host.calculator.error
    property string copyStatus: ""
    // Keep the same input and keypad objects when the window changes orientation.
    readonly property bool wideLayout: scroll.availableWidth >= 680
    property var closeIntent: null
    property var closeApproved: null
    function closeDecision(composing, dirty, approved) {
        if (composing) return "wait"
        if (dirty && !approved) return "confirm"
        return "close"
    }

    function closeIntentCurrent(intent) {
        return !!intent && visible && !notebook.composing && !notebook.fileOperationActive
            && intent.revision === notebook.sourceRevision
    }
    function restoreNotebook() {
        if (!visible || notebook.fileOperationActive) return
        if (!notebook.visible) notebook.open()
        Qt.callLater(notebook.focusEditor)
    }
    function approveNotebookClose() {
        closeApproved = closeIntentCurrent(closeIntent) ? closeIntent : null
    }
    function finishNotebookClose(intent) {
        if (!intent || closeApproved !== intent) return false
        if (!closeIntentCurrent(intent)) {
            closeApproved = null
            restoreNotebook()
            return false
        }
        close()
        return true
    }
    function requestWindowClose(event) {
        if (notebook.fileOperationActive || discardNotebook.visible) {
            event.accepted = false
            return
        }
        const decision = closeDecision(notebook.composing, notebook.dirty,
            closeIntentCurrent(closeApproved))
        // Every window close attempt consumes the approval. An uncommitted
        // input or later source revision can never inherit an older approval.
        closeApproved = null
        if (decision !== "close") {
            event.accepted = false
            if (decision === "confirm") {
                closeIntent = {revision: notebook.sourceRevision}
                discardNotebook.open()
            }
            return
        }
        closeIntent = null
        host.disableAssistant()
        host.clearCalculationHistory()
    }
    onClosing: event => requestWindowClose(event)
    MallowConfirmDialog {
        id: discardNotebook
        objectName: "calculatorDiscardNotebookDialog"
        parent: Overlay.overlay
        theme: root.theme
        width: Math.min(root.width - 24, 440)
        title: qsTr("저장하지 않은 계산 노트")
        message: root.closeIntentCurrent(root.closeIntent)
            ? qsTr("앱을 닫으면 저장하지 않은 계산 노트가 사라집니다.")
            : qsTr("계산 노트가 변경되었습니다. 노트로 돌아가 다시 확인하세요.")
        confirmationEnabled: root.closeIntentCurrent(root.closeIntent)
        confirmationText: qsTr("저장하지 않고 닫기")
        cancelText: qsTr("노트로 돌아가기")
        onRejected: root.closeApproved = null
        onAccepted: root.approveNotebookClose()
        onClosed: {
            const intent = root.closeIntent
            root.closeIntent = null
            if (intent && root.closeApproved === intent)
                Qt.callLater(() => root.finishNotebookClose(intent))
            else root.restoreNotebook()
        }
    }
    Loader {
        id: historyLoader
        objectName: "calculatorHistoryLoader"
        active: false
        property bool searchOnOpen: false
        sourceComponent: Component {
            CalculatorHistory {
                id: historyDialog
                parent: Overlay.overlay
                theme: root.theme
                entries: root.host.calculationHistory
                copyText: text => root.host.copyText(text)
                onReuseRequested: (entryId, useAnswer) => {
                    if (root.host.reuseCalculation(entryId, useAnswer)) {
                        historyDialog.restoreInputFocus = true
                        historyDialog.close()
                    }
                }
                onClearRequested: root.host.clearCalculationHistory()
                onClosed: {
                    const reuse = historyDialog.restoreInputFocus
                    const returnToExpression = historyDialog.returnToExpression
                    historyDialog.restoreInputFocus = false
                    historyDialog.returnToExpression = false
                    Qt.callLater(() => {
                        if (historyDialog.visible) return
                        // Destroy closed delegates; the session history remains in the host.
                        historyLoader.active = false
                        if (!root.visible) return
                        if (reuse) {
                            expression.forceActiveFocus()
                            expression.cursorPosition = expression.text.length
                        } else if (returnToExpression) {
                            expression.forceActiveFocus()
                        } else {
                            historyButton.forceActiveFocus()
                        }
                    })
                }
            }
        }
        onLoaded: {
            item.searchActive = searchOnOpen
            item.returnToExpression = searchOnOpen
            item.open()
        }
    }
    CalculatorNotebook {
        id: notebook
        parent: Overlay.overlay
        theme: root.theme
        host: root.host
        onReturnRequested: if (root.visible) expression.forceActiveFocus()
    }
    Shortcut {
        sequence: "Ctrl+Shift+N"
        enabled: !notebook.visible && !historyLoader.active && !expression.inputMethodComposing
        onActivated: notebook.open()
    }
    function openHistory(search) {
        if (expression.inputMethodComposing) return
        historyLoader.searchOnOpen = search
        if (historyLoader.item) {
            historyLoader.item.searchActive = search
            historyLoader.item.returnToExpression = search
            historyLoader.item.open()
        } else historyLoader.active = true
    }
    // Feedback describes the previous result only.
    onAnswerChanged: copyStatus = ""

    function copyAnswer() {
        copyStatus = host.copyText(answer) ? qsTr("복사했습니다") : qsTr("복사하지 못했습니다")
        copyStatusTimer.restart()
    }
    Timer {
        id: copyStatusTimer
        interval: 2000
        onTriggered: root.copyStatus = ""
    }

    function evaluate() {
        host.evaluateCalculator()
    }
    function continueFromAnswer(operator) {
        if (!["+", "-", "−", "*", "×", "/", "÷"].includes(operator)
                || expression.inputMethodComposing || !answer.length
                || expression.cursorPosition !== expression.text.length
                || expression.selectionStart !== expression.selectionEnd
                || answer.length + operator.length > expression.maximumLength) return false
        replaceExpression(answer + operator)
        return true
    }
    // Edit through the field's own operations: assigning `text` from script
    // would end its binding to the host, and a reused or accepted expression
    // would then no longer reach the field.
    function replaceExpression(value) {
        expression.remove(0, expression.text.length)
        expression.insert(0, value)
        expression.cursorPosition = value.length
    }
    function key(text) {
        if (text === "AC") {
            expression.clear()
        } else if (text === "=") {
            evaluate()
            return
        } else if (text === "⌫") {
            if (expression.selectionStart !== expression.selectionEnd)
                expression.remove(expression.selectionStart, expression.selectionEnd)
            else if (expression.cursorPosition > 0)
                expression.remove(expression.cursorPosition - 1, expression.cursorPosition)
        } else if (continueFromAnswer(text)) {
            // The completed result is the left operand of the next calculation.
        } else {
            const start = expression.selectionStart
            const end = expression.selectionEnd
            if (expression.text.length - (end - start) + text.length <= expression.maximumLength) {
                expression.remove(start, end)
                expression.insert(start, text)
                expression.cursorPosition = start + text.length
            }
        }
        expression.forceActiveFocus()
    }

    ScrollView {
        id: scroll
        anchors.fill: parent
        contentWidth: availableWidth
        clip: true
        ColumnLayout {
            width: scroll.availableWidth
            spacing: 10
            // Feedback shares the heading row so the keypad never jumps.
            RowLayout {
                Layout.fillWidth: true
                Layout.margins: 12
                spacing: 8
                MallowLabel {
                    theme: root.theme
                    heading: true
                    text: qsTr("계산기")
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    wrapMode: Text.NoWrap
                    elide: Text.ElideRight
                }
                MallowLabel {
                    theme: root.theme
                    objectName: "copyFeedback"
                    Accessible.role: Accessible.AlertMessage
                    Accessible.name: text
                    visible: text.length > 0
                    Layout.minimumWidth: 0
                    Layout.preferredWidth: Math.min(implicitWidth, Math.max(48, scroll.availableWidth - 200))
                    wrapMode: Text.NoWrap
                    elide: Text.ElideRight
                    text: root.copyStatus
                }
                MallowButton {
                    theme: root.theme
                    objectName: "openCalculationNotebook"
                    text: qsTr("노트")
                    Accessible.name: qsTr("계산 노트 열기")
                    enabled: !historyLoader.active && !expression.inputMethodComposing
                    onClicked: notebook.open()
                }
                MallowButton {
                    id: historyButton
                    objectName: "openCalculationHistory"
                    theme: root.theme
                    text: qsTr("기록")
                    Accessible.name: qsTr("계산 기록 열기")
                    enabled: !expression.inputMethodComposing
                    Accessible.description: qsTr("계산식 입력 중 Ctrl+H로 기록 검색을 열 수 있습니다.")
                    onClicked: root.openHistory(false)
                }
            }
            GridLayout {
                columns: root.wideLayout ? 2 : 1
                columnSpacing: 12
                rowSpacing: 10
                Layout.fillWidth: true
                Layout.leftMargin: 12
                Layout.rightMargin: 12
                MallowCard {
                    objectName: "calculatorDisplay"
                    theme: root.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: 320
                    Layout.alignment: Qt.AlignTop
                    implicitHeight: display.implicitHeight + 24
                    ColumnLayout {
                        id: display
                        anchors.fill: parent
                        anchors.margins: 12
                        MallowField {
                            id: expression
                            objectName: "expression"
                            theme: root.theme
                            Layout.fillWidth: true
                            maximumLength: 128
                            placeholderText: qsTr("예: 1,920 × 1,080")
                            Accessible.name: qsTr("계산할 식")
                            Accessible.description: qsTr("천 단위 쉼표를 포함한 숫자를 입력할 수 있습니다. 계산 후 식 끝에서 사칙연산자를 누르면 결과로 이어 계산합니다. 식 중간에서는 원래 식을 수정합니다.")
                            onAccepted: root.evaluate()
                            onInputMethodComposingChanged: root.host.setCalculatorComposing(inputMethodComposing)
                            text: root.host.calculator.expression
                            onTextChanged: {
                                if (text !== root.host.calculator.expression)
                                    root.host.editCalculator(text)
                            }
                            Keys.onEscapePressed: clear()
                            Keys.onPressed: event => {
                                if (!inputMethodComposing && event.modifiers === Qt.ControlModifier
                                        && event.key === Qt.Key_H) {
                                    event.accepted = true
                                    if (!event.isAutoRepeat) root.openHistory(true)
                                    return
                                }
                                if (!inputMethodComposing && event.modifiers === (Qt.ControlModifier | Qt.ShiftModifier)
                                        && event.key === Qt.Key_C && root.answer.length > 0) {
                                    event.accepted = true
                                    if (!event.isAutoRepeat) root.copyAnswer()
                                    return
                                }
                                if (!(event.modifiers & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier))
                                        && root.continueFromAnswer(event.text))
                                    event.accepted = true
                            }
                        }
                        MallowLabel {
                            theme: root.theme
                            text: qsTr("10% = 0.1 · 할인: 200 × (1 − 10%)")
                            Layout.fillWidth: true
                            font.pixelSize: root.theme.caption
                        }
                        MallowLabel {
                            objectName: "result"
                            theme: root.theme
                            heading: true
                            // A result is the main content, not another section heading.
                            font.pixelSize: Math.max(root.theme.section, Math.round(root.theme.body * 2))
                            text: CalculatorFormat.displayAnswer(root.answer) || "—"
                            horizontalAlignment: Text.AlignRight
                            wrapMode: Text.WrapAnywhere
                            Layout.fillWidth: true
                            Accessible.name: qsTr("계산 결과: %1").arg(text)
                        }
                        MallowLabel {
                            theme: root.theme
                            objectName: "error"
                            visible: root.errorText.length > 0
                            text: root.errorText
                            Layout.fillWidth: true
                        }
                        RowLayout {
                            MallowButton {
                                theme: root.theme
                                text: qsTr("복사")
                                objectName: "copy"
                                Accessible.description: qsTr("계산식 입력 중 Ctrl+Shift+C로 결과만 복사할 수 있습니다.")
                                enabled: root.answer.length > 0
                                Layout.fillWidth: true
                                onClicked: root.copyAnswer()
                            }
                            MallowButton {
                                theme: root.theme
                                objectName: "useCalculatorResult"
                                text: qsTr("결과 사용")
                                enabled: root.answer.length > 0
                                Layout.fillWidth: true
                                onClicked: {
                                    root.replaceExpression(root.answer)
                                    expression.forceActiveFocus()
                                }
                            }
                        }
                    }
                }
                GridLayout {
                    objectName: "calculatorKeypad"
                    columns: 4
                    columnSpacing: 8
                    rowSpacing: 8
                    Layout.fillWidth: true
                    Layout.preferredWidth: 320
                    Layout.alignment: Qt.AlignTop
                    Repeater {
                        model: ["AC", "(", ")", "⌫", "7", "8", "9", "÷",
                                "4", "5", "6", "×", "1", "2", "3", "−",
                                "0", ".", "%", "+", "="]
                        MallowButton {
                            required property string modelData
                            objectName: "key" + modelData
                            theme: root.theme
                            text: modelData
                            primary: modelData === "="
                            readonly property bool operatorKey: ["÷", "×", "−", "+", "="].includes(modelData)
                            font.bold: operatorKey
                            font.pixelSize: operatorKey ? Math.round(root.theme.body * 1.2) : root.theme.body
                            Layout.fillWidth: true
                            Layout.preferredWidth: 48
                            Layout.columnSpan: modelData === "=" ? 4 : 1
                            Accessible.name: modelData === "⌫" ? qsTr("한 글자 지우기")
                                             : modelData === "AC" ? qsTr("모두 지우기")
                                             : modelData === "%" ? qsTr("백분율, 100으로 나누기")
                                             : modelData === "÷" ? qsTr("나누기")
                                             : modelData === "×" ? qsTr("곱하기")
                                             : modelData === "−" ? qsTr("빼기")
                                             : modelData === "+" ? qsTr("더하기")
                                             : modelData === "(" ? qsTr("여는 괄호")
                                             : modelData === ")" ? qsTr("닫는 괄호")
                                             : modelData === "." ? qsTr("소수점")
                                             : modelData === "=" ? qsTr("계산") : text
                            onClicked: root.key(modelData)
                        }
                    }
                }
            }
            MallowCard {
                objectName: "assistantCard"
                theme: root.theme
                // Developer-only surface, enabled by --ai-demo.
                visible: root.host.assistant.demo
                Layout.fillWidth: true
                Layout.leftMargin: 12
                Layout.rightMargin: 12
                implicitHeight: assistantPanel.implicitHeight + 24
                ColumnLayout {
                    id: assistantPanel
                    anchors.fill: parent
                    anchors.margins: 12
                    MallowLabel {
                        theme: root.theme
                        text: qsTr("Mallow AI 제안 · 개발용")
                        heading: true
                        Layout.fillWidth: true
                    }
                    MallowLabel {
                        theme: root.theme
                        text: root.host.assistant.active
                              ? qsTr("5분 동안 이 계산기의 제안만 허용합니다. 입력과 결과는 공유하지 않습니다. 현재 실제 AI 연결은 준비 중입니다.")
                              : qsTr("기본 꺼짐 · 로컬 연동 개발용입니다. 승인 전에는 계산기가 바뀌지 않습니다.")
                        Layout.fillWidth: true
                    }
                    MallowButton {
                        objectName: "toggleAssistant"
                        theme: root.theme
                        text: root.host.assistant.active ? qsTr("연결 종료") : qsTr("계산 제안 허용")
                        Layout.fillWidth: true
                        onClicked: {
                            if (root.host.assistant.active) root.host.disableAssistant()
                            else root.host.enableAssistant()
                        }
                    }
                    MallowButton {
                        objectName: "demoProposal"
                        theme: root.theme
                        visible: root.host.assistant.active && root.host.assistant.demo
                        enabled: !root.host.assistant.pending.id
                        Layout.fillWidth: true
                        text: qsTr("오프라인 예제 제안")
                        onClicked: root.host.demoProposal()
                    }
                    MallowLabel {
                        theme: root.theme
                        visible: !!root.host.assistant.pending.id
                        Layout.fillWidth: true
                        text: qsTr("AI 계산 제안 (현재 식을 대체합니다)")
                        font.bold: true
                    }
                    MallowLabel {
                        theme: root.theme
                        objectName: "proposalText"
                        visible: !!root.host.assistant.pending.id
                        Layout.fillWidth: true
                        text: root.host.assistant.pending.id
                              ? root.host.assistant.pending.expression + " = " + root.host.assistant.pending.answer : ""
                        textFormat: Text.PlainText
                        wrapMode: Text.WrapAnywhere
                    }
                    RowLayout {
                        visible: !!root.host.assistant.pending.id
                        MallowButton {
                            theme: root.theme
                            objectName: "rejectProposal"
                            Layout.fillWidth: true
                            text: qsTr("거절")
                            onClicked: root.host.rejectAssistant(root.host.assistant.pending.id)
                        }
                        MallowButton {
                            theme: root.theme
                            primary: true
                            objectName: "acceptProposal"
                            Layout.fillWidth: true
                            text: qsTr("적용")
                            enabled: !expression.inputMethodComposing
                            onClicked: root.host.acceptAssistant(root.host.assistant.pending.id,
                                                                root.host.assistant.pending.baseRevision)
                        }
                    }
                }
            }
            Item { Layout.preferredHeight: 12 }
        }
    }
}
