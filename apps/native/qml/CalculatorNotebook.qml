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
    closePolicy: editor.inputMethodComposing ? Popup.NoAutoClose : Popup.CloseOnEscape
    anchors.centerIn: parent
    width: Math.min(1000, parent.width - 16)
    height: Math.min(760, parent.height - 16)
    padding: 8
    readonly property bool wide: availableWidth >= 640
    property var calculation: ({rows: [], error: ""})
    property string calculatedSource: ""
    readonly property bool current: calculatedSource === editor.text && !editor.inputMethodComposing
    property string copyStatus: ""
    property bool savingReport: false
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

    function refresh() {
        if (!visible || editor.inputMethodComposing) return
        const source = editor.text
        calculation = host.evaluateNotebook(source)
        calculatedSource = source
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

    FileDialog {
        id: loadDialog
        title: qsTr("계산 노트 열기")
        nameFilters: [qsTr("텍스트 노트 (*.txt)")]
        onAccepted: {
            const result = notebook.host.loadNotebook(selectedFile)
            if (result.ok) {
                editor.text = result.source
                notebook.savedSource = editor.text
                notebook.refresh()
                notebook.copyStatus = qsTr("계산 노트를 열었습니다.")
            } else notebook.copyStatus = result.error
        }
    }
    FileDialog {
        id: saveDialog
        title: notebook.savingReport ? qsTr("계산 결과 보고서 저장") : qsTr("계산 노트 저장")
        fileMode: FileDialog.SaveFile
        defaultSuffix: "txt"
        nameFilters: [qsTr("텍스트 노트 (*.txt)")]
        onAccepted: {
            const source = editor.text
            const result = notebook.host.saveNotebook(selectedFile, source, notebook.savingReport)
            if (result.ok) {
                if (!notebook.savingReport) notebook.savedSource = source
                notebook.copyStatus = qsTr("새 텍스트 파일로 저장했습니다.")
            } else notebook.copyStatus = result.error
        }
    }
    MallowConfirmDialog {
        id: replaceDialog
        theme: notebook.theme
        width: Math.min(notebook.width - 16, 420)
        title: qsTr("미저장 계산 노트")
        message: qsTr("저장하지 않은 내용을 다른 노트로 바꿀까요? 기존 파일은 변경하지 않습니다.")
        confirmationText: qsTr("다른 노트 열기")
        onAccepted: loadDialog.open()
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
                            onTextChanged: notebook.schedule()
                            onInputMethodComposingChanged: notebook.schedule()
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
                        visible: text.length > 0
                        Layout.fillWidth: true
                        textFormat: Text.PlainText
                        text: !notebook.current ? qsTr("계산 대기 중…") : notebook.calculation.error
                    }
                    ListView {
                        id: results
                        objectName: "calculationNotebookResults"
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true
                        spacing: 4
                        model: notebook.current ? notebook.calculation.rows : []
                        ScrollBar.vertical: ScrollBar {}
                        Accessible.name: qsTr("계산 노트의 줄별 결과")
                        delegate: RowLayout {
                            id: row
                            required property var modelData
                            width: results.width
                            height: implicitHeight
                            spacing: 6
                            BodyButton {
                                text: row.modelData.line.toString()
                                objectName: "notebookJump" + row.modelData.line
                                Accessible.name: qsTr("%1번째 줄로 이동").arg(row.modelData.line)
                                onClicked: notebook.jump(row.modelData.line)
                            }
                            MallowLabel {
                                theme: notebook.theme
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                textFormat: Text.PlainText
                                wrapMode: Text.WrapAnywhere
                                objectName: "notebookResult" + row.modelData.line
                                text: row.modelData.kind === "error" ? row.modelData.error
                                    : row.modelData.kind === "result" ? (row.modelData.name ? row.modelData.name + " = " : "") + row.modelData.result
                                    : "—"
                                font.bold: row.modelData.kind === "result"
                            }
                            BodyButton {
                                visible: row.modelData.kind === "result"
                                text: qsTr("복사")
                                objectName: "notebookCopy" + row.modelData.line
                                enabled: notebook.current
                                Accessible.name: qsTr("%1번째 줄의 결과 복사").arg(row.modelData.line)
                                onClicked: {
                                    notebook.copyStatus = notebook.host.copyText(row.modelData.result)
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
                    enabled: !editor.inputMethodComposing
                    onClicked: {
                        if (notebook.dirty) replaceDialog.open()
                        else loadDialog.open()
                    }
                }
                BodyButton {
                    objectName: "notebookSave"
                    text: qsTr("노트 저장")
                    Layout.fillWidth: true
                    enabled: notebook.current && !notebook.calculation.error
                    onClicked: { notebook.savingReport = false; saveDialog.open() }
                }
                BodyButton {
                    objectName: "notebookReport"
                    text: qsTr("결과 저장")
                    Layout.fillWidth: true
                    enabled: notebook.current && !notebook.calculation.error
                    onClicked: { notebook.savingReport = true; saveDialog.open() }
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
                enabled: !editor.inputMethodComposing
                onClicked: notebook.close()
            }
        }
    }
}
