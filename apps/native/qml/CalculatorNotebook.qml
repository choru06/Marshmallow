import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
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

    contentItem: ColumnLayout {
        spacing: 6
        MallowLabel {
            theme: notebook.theme
            Layout.fillWidth: true
            text: qsTr("줄마다 계산 · price = 1200 · $price × 3 · $ans · $2 · # 설명")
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
                        MallowButton {
                            theme: notebook.theme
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
                        MallowButton {
                            theme: notebook.theme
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
        MallowLabel {
            theme: notebook.theme
            Layout.fillWidth: true
            text: notebook.copyStatus || qsTr("이 창에서만 유지됩니다. 파일 저장 및 AI 연결 없음.")
            font.pixelSize: notebook.theme.caption
        }
        RowLayout {
            Layout.fillWidth: true
            MallowButton {
                theme: notebook.theme
                text: qsTr("예제 입력")
                Layout.fillWidth: true
                enabled: !editor.text.length && !editor.inputMethodComposing
                onClicked: {
                    editor.insert(0, "# 프로젝트 비용\nprice = 1200\ncount = 3\n$price × $count\n$ans × (1-10%)")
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
