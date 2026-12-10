import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import Marshmallow.Kit 1.0

Dialog {
    id: notebook
    required property var theme
    required property var host
    title: qsTr("계산 노트")
    modal: true
    // Clicking outside must not dismiss the workspace; don't interrupt an IME.
    closePolicy: editor.inputMethodComposing || fileOperationActive ? Popup.NoAutoClose : Popup.CloseOnEscape
    anchors.centerIn: parent
    width: Math.min(1000, parent.width - 16)
    height: Math.min(760, parent.height - 16)
    padding: 8
    readonly property bool wide: availableWidth >= 640
    property var calculation: ({rows: [], error: ""})
    property string calculatedSource: ""
    property bool hasCalculated: false
    readonly property bool current: hasCalculated && calculatedSource === editor.text && !editor.inputMethodComposing
    ListModel { id: resultModel }
    property string copyStatus: ""
    property bool savingReport: false
    property double sourceRevision: 0
    property var fileIntent: null
    property var replacementIntent: null
    property bool replacementApproved: false
    readonly property bool fileOperationActive: fileIntent !== null || replaceDialog.visible
        || loadDialog.visible || saveDialog.visible
    property string savedSource: ""
    readonly property bool dirty: editor.text !== savedSource
    readonly property bool composing: editor.inputMethodComposing
    function focusEditor() {
        if (visible) editor.forceActiveFocus()
    }
    signal returnRequested()

    background: Rectangle {
        color: notebook.theme.card
        radius: notebook.theme.radius
        border.color: notebook.theme.tint
    }

    function syncResults(rows) {
        const common = Math.min(resultModel.count, rows.length)
        for (let i = 0; i < rows.length; ++i) {
            const source = rows[i]
            const data = {lineNumber: source.line, rowKind: source.kind,
                          variableName: source.name, valueText: source.result,
                          errorText: source.error}
            if (i >= common) {
                resultModel.append(data)
            } else {
                const previous = resultModel.get(i)
                if (previous.lineNumber !== data.lineNumber || previous.rowKind !== data.rowKind
                        || previous.variableName !== data.variableName || previous.valueText !== data.valueText
                        || previous.errorText !== data.errorText)
                    resultModel.set(i, data)
            }
        }
        if (resultModel.count > rows.length)
            resultModel.remove(rows.length, resultModel.count - rows.length)
    }

    function refresh() {
        if (!visible || editor.inputMethodComposing) return
        delay.stop()
        if (current) return
        const source = editor.text
        const next = host.evaluateNotebook(source)
        calculation = next
        syncResults(next.rows)
        calculatedSource = source
        hasCalculated = true
    }

    function schedule() {
        copyStatus = ""
        delay.stop()
        if (visible && !editor.inputMethodComposing) delay.restart()
    }

    function jump(line) {
        if (!current) return
        const lines = editor.text.split("\n")
        if (line < 1 || line > lines.length) return
        let start = 0
        for (let i = 0; i < line - 1; ++i) start += lines[i].length + 1
        editor.forceActiveFocus()
        editor.select(start, start + lines[line - 1].length)
    }

    // Authorization belongs to one exact committed source observation. A
    // text change or IME preedit retires it even if the text later matches.
    function intentCurrent(intent, kind) {
        return !!intent && fileIntent === intent && intent.kind === kind
            && visible && !composing && intent.revision === sourceRevision
    }
    function clearFileIntent(intent) {
        if (fileIntent === intent) fileIntent = null
    }
    function rejectFileIntent(intent) {
        clearFileIntent(intent)
        if (visible) copyStatus = qsTr("노트가 변경되었습니다. 파일 작업을 다시 선택하세요.")
        return false
    }
    function requestLoad() {
        if (!visible || composing || fileOperationActive) return false
        const intent = {kind: "load", revision: sourceRevision}
        fileIntent = intent
        if (dirty) {
            replacementIntent = intent
            replacementApproved = false
            replaceDialog.open()
        } else loadDialog.open()
        return true
    }
    function continueLoad(intent) {
        if (fileIntent !== intent) return false
        if (!intentCurrent(intent, "load")) return rejectFileIntent(intent)
        loadDialog.open()
        return true
    }
    function requestSave(report) {
        if (!visible || composing || fileOperationActive || !current || calculation.error) return false
        fileIntent = {kind: report ? "report" : "save", revision: sourceRevision}
        savingReport = report
        saveDialog.open()
        return true
    }
    function acceptLoad(url) {
        const intent = fileIntent
        if (!intentCurrent(intent, "load")) return rejectFileIntent(intent)
        const result = host.loadNotebook(url)
        if (!intentCurrent(intent, "load")) return rejectFileIntent(intent)
        clearFileIntent(intent)
        if (!result.ok) { copyStatus = result.error; return false }
        // A different file is a new reading context, not a typing edit.
        hasCalculated = false
        resultModel.clear()
        editor.text = result.source
        savedSource = editor.text
        refresh()
        copyStatus = qsTr("계산 노트를 열었습니다.")
        return true
    }
    function acceptSave(url) {
        const intent = fileIntent
        if (!intent || (intent.kind !== "save" && intent.kind !== "report")
                || !intentCurrent(intent, intent.kind) || !current || calculation.error)
            return rejectFileIntent(intent)
        const report = intent.kind === "report"
        const source = editor.text
        const result = host.saveNotebook(url, source, report)
        if (fileIntent !== intent) return false
        clearFileIntent(intent)
        if (!result.ok) { copyStatus = result.error; return false }
        if (!report) savedSource = source
        copyStatus = sourceRevision === intent.revision
            ? qsTr("새 텍스트 파일로 저장했습니다.")
            : qsTr("선택했던 노트를 저장했습니다. 이후 변경 내용은 남아 있습니다.")
        return true
    }

    FileDialog {
        id: loadDialog
        title: qsTr("계산 노트 열기")
        nameFilters: [qsTr("텍스트 노트 (*.txt)")]
        onAccepted: notebook.acceptLoad(selectedFile)
        onRejected: if (notebook.fileIntent && notebook.fileIntent.kind === "load")
            notebook.clearFileIntent(notebook.fileIntent)
    }
    FileDialog {
        id: saveDialog
        title: notebook.savingReport ? qsTr("계산 결과 보고서 저장") : qsTr("계산 노트 저장")
        fileMode: FileDialog.SaveFile
        defaultSuffix: "txt"
        nameFilters: [qsTr("텍스트 노트 (*.txt)")]
        onAccepted: notebook.acceptSave(selectedFile)
        onRejected: if (notebook.fileIntent && notebook.fileIntent.kind !== "load")
            notebook.clearFileIntent(notebook.fileIntent)
    }
    MallowConfirmDialog {
        id: replaceDialog
        theme: notebook.theme
        width: Math.min(notebook.width - 16, 420)
        title: qsTr("미저장 계산 노트")
        message: notebook.intentCurrent(notebook.replacementIntent, "load")
            ? qsTr("저장하지 않은 내용을 다른 노트로 바꿀까요? 기존 파일은 변경하지 않습니다.")
            : qsTr("노트가 변경되었습니다. 취소하고 다시 선택하세요.")
        confirmationText: qsTr("다른 노트 열기")
        confirmationEnabled: notebook.intentCurrent(notebook.replacementIntent, "load")
        onAccepted: notebook.replacementApproved = confirmationEnabled
        onRejected: notebook.replacementApproved = false
        onClosed: {
            const intent = notebook.replacementIntent
            const approved = notebook.replacementApproved
            notebook.replacementIntent = null
            notebook.replacementApproved = false
            if (approved) Qt.callLater(() => notebook.continueLoad(intent))
            else notebook.clearFileIntent(intent)
        }
    }

    Timer {
        id: delay
        interval: 180
        onTriggered: notebook.refresh()
    }
    onOpened: {
        refresh()
        editor.forceActiveFocus()
    }
    onClosed: {
        delay.stop()
        fileIntent = null
        replacementIntent = null
        replacementApproved = false
        returnRequested()
    }

    function revealBodyFocus() {
        const item = bodyView.focusedControl
        if (!visible || !item || !item.activeFocus) return
        const viewport = bodyView.contentItem
        const top = item.mapToItem(body, 0, 0).y
        const bottom = top + Math.min(item.height, bodyView.availableHeight)
        let targetY = viewport.contentY
        if (top < targetY)
            targetY = top
        else if (bottom > targetY + bodyView.availableHeight)
            targetY = bottom - bodyView.availableHeight
        viewport.contentY = Math.max(0, Math.min(targetY, bodyView.contentHeight - bodyView.availableHeight))
    }

    component BodyButton: MallowButton {
        id: button
        theme: notebook.theme
        onActiveFocusChanged: if (activeFocus) bodyView.focusControl(button)
    }

    contentItem: ScrollView {
        id: bodyView
        clip: true
        contentWidth: availableWidth
        contentHeight: Math.max(availableHeight, body.Layout.minimumHeight)
        property Item focusedControl
        onAvailableWidthChanged: Qt.callLater(notebook.revealBodyFocus)
        onAvailableHeightChanged: Qt.callLater(notebook.revealBodyFocus)

        function focusControl(control) {
            focusedControl = control
            notebook.revealBodyFocus()
        }

        ColumnLayout {
            id: body
            width: bodyView.availableWidth
            height: bodyView.contentHeight
            spacing: 6
            MallowLabel {
                theme: notebook.theme
                Layout.fillWidth: true
                text: qsTr("줄마다 계산 · 가격 = 1200원 · $가격 × 3 · $ans · # 설명")
                font.pixelSize: notebook.theme.caption
            }

            GridLayout {
                columns: notebook.wide ? 2 : 1
                columnSpacing: 8
                rowSpacing: 6
                Layout.fillWidth: true
                Layout.fillHeight: true

                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.preferredWidth: notebook.wide ? 480 : -1
                    Layout.preferredHeight: notebook.wide ? -1 : 180
                    Layout.minimumHeight: 90
                    MallowLabel {
                        theme: notebook.theme
                        text: qsTr("수식 및 설명")
                        heading: true
                        Layout.fillWidth: true
                    }
                    ScrollView {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true
                        contentWidth: availableWidth
                        MallowTextArea {
                            id: editor
                            objectName: "calculationNotebookSource"
                            theme: notebook.theme
                            placeholderText: qsTr("한 줄에 하나씩 계산하세요.")
                            Accessible.name: qsTr("계산 노트 수식")
                            persistentSelection: true
                            onTextChanged: { notebook.sourceRevision += 1; notebook.schedule() }
                            onInputMethodComposingChanged: { notebook.sourceRevision += 1; notebook.schedule() }
                            onActiveFocusChanged: if (activeFocus) bodyView.focusControl(editor)
                        }
                    }
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.preferredWidth: notebook.wide ? 320 : -1
                    Layout.preferredHeight: notebook.wide ? -1 : 180
                    Layout.minimumHeight: 90
                    MallowLabel {
                        theme: notebook.theme
                        text: qsTr("줄별 결과")
                        heading: true
                        Layout.fillWidth: true
                    }
                    MallowLabel {
                        theme: notebook.theme
                        objectName: "calculationNotebookStatus"
                        Layout.fillWidth: true
                        textFormat: Text.PlainText
                        text: !notebook.current
                            ? (resultModel.count ? qsTr("이전 결과 · 계산 대기 중…") : qsTr("계산 대기 중…"))
                            : (notebook.calculation.error || qsTr("%1줄 · 계산 완료").arg(resultModel.count))
                    }
                    ListView {
                        id: results
                        objectName: "calculationNotebookResults"
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true
                        spacing: 4
                        model: resultModel
                        ScrollBar.vertical: ScrollBar {}
                        Accessible.name: notebook.current ? qsTr("계산 노트의 줄별 결과")
                                                          : qsTr("이전 계산 결과 · 갱신 대기 중")
                        delegate: RowLayout {
                            id: row
                            required property int lineNumber
                            required property string rowKind
                            required property string variableName
                            required property string valueText
                            required property string errorText
                            width: results.width
                            height: implicitHeight
                            spacing: 6
                            BodyButton {
                                text: row.lineNumber.toString()
                                objectName: "notebookJump" + row.lineNumber
                                enabled: notebook.current
                                Accessible.name: qsTr("%1번째 줄로 이동").arg(row.lineNumber)
                                onClicked: notebook.jump(row.lineNumber)
                            }
                            MallowLabel {
                                theme: notebook.theme
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                textFormat: Text.PlainText
                                wrapMode: Text.WrapAnywhere
                                objectName: "notebookResult" + row.lineNumber
                                text: row.rowKind === "error" ? row.errorText
                                    : row.rowKind === "result" ? (row.variableName ? row.variableName + " = " : "") + row.valueText
                                    : "—"
                                font.bold: row.rowKind === "result"
                            }
                            BodyButton {
                                visible: row.rowKind === "result"
                                text: qsTr("복사")
                                objectName: "notebookCopy" + row.lineNumber
                                enabled: notebook.current
                                Accessible.name: qsTr("%1번째 줄의 결과 복사").arg(row.lineNumber)
                                onClicked: {
                                    if (!notebook.current) return
                                    notebook.copyStatus = notebook.host.copyText(row.valueText)
                                        ? qsTr("결과를 복사했습니다.") : qsTr("복사하지 못했습니다.")
                                }
                            }
                        }
                    }
                }
            }
            GridLayout {
                columns: notebook.availableWidth >= 600 ? 4 : 2
                Layout.fillWidth: true
                BodyButton {
                    objectName: "notebookLoad"
                    text: qsTr("노트 열기")
                    Layout.fillWidth: true
                    enabled: !editor.inputMethodComposing && !notebook.fileOperationActive
                    onClicked: notebook.requestLoad()
                }
                BodyButton {
                    objectName: "notebookSave"
                    text: qsTr("노트 저장")
                    Layout.fillWidth: true
                    enabled: notebook.current && !notebook.calculation.error && !notebook.fileOperationActive
                    onClicked: notebook.requestSave(false)
                }
                BodyButton {
                    objectName: "notebookReport"
                    text: qsTr("결과 저장")
                    Layout.fillWidth: true
                    enabled: notebook.current && !notebook.calculation.error && !notebook.fileOperationActive
                    onClicked: notebook.requestSave(true)
                }
                BodyButton {
                    objectName: "notebookCopyReport"
                    text: qsTr("전체 복사")
                    Layout.fillWidth: true
                    enabled: notebook.current && !notebook.calculation.error
                    onClicked: notebook.copyStatus = notebook.host.copyNotebookReport(editor.text)
                        ? qsTr("계산 결과 전체를 복사했습니다.") : qsTr("복사하지 못했습니다.")
                }
            }
            MallowLabel {
                theme: notebook.theme
                Layout.fillWidth: true
                text: notebook.copyStatus || (notebook.dirty ? qsTr("미저장 노트 · 원본 파일은 덮어쓰지 않습니다.") : qsTr("로컬 노트 · AI 연결 없음."))
                font.pixelSize: notebook.theme.caption
            }
        }
    }

    footer: Item {
        implicitHeight: footerActions.implicitHeight + 16
        RowLayout {
            id: footerActions
            anchors.fill: parent
            anchors.margins: 8
            MallowButton {
                theme: notebook.theme
                text: qsTr("예제 입력")
                Layout.fillWidth: true
                enabled: !editor.text.length && !editor.inputMethodComposing
                onClicked: {
                    editor.insert(0, "# 프로젝트 비용\n가격 = 1200원\n수량 = 3\n$가격 × $수량\n$ans × (1-10%)\n택배비 3500원 + 상품 12900원")
                    editor.forceActiveFocus()
                }
            }
            MallowButton {
                theme: notebook.theme
                objectName: "closeCalculationNotebook"
                text: notebook.availableWidth < 360 ? qsTr("계산기로") : qsTr("계산기로 돌아가기")
                Accessible.name: qsTr("계산기로 돌아가기")
                Layout.fillWidth: true
                primary: true
                enabled: !editor.inputMethodComposing && !notebook.fileOperationActive
                onClicked: if (!notebook.fileOperationActive) notebook.close()
            }
        }
    }
}
