import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

Dialog {
    id: panel
    required property var theme
    required property var host
    property string taskId: ""
    property double revision: 0
    property string status: ""
    property bool deleting: false
    readonly property bool composing: titleField.inputMethodComposing || projectField.inputMethodComposing
        || dateField.inputMethodComposing || details.inputMethodComposing || checklist.inputMethodComposing
    signal committed()
    title: taskId ? qsTr("할 일 수정") : qsTr("새 할 일")
    anchors.centerIn: parent
    width: Math.min(560, parent.width - 16)
    height: Math.min(690, parent.height - 16)
    modal: true
    closePolicy: Popup.NoAutoClose
    padding: 10
    property string initialDraft: ""
    readonly property string currentDraft: JSON.stringify([taskId, titleField.text,
        projectField.text, dateField.text, details.text, checklist.text])
    readonly property bool dirty: visible && (currentDraft !== initialDraft
        || (!taskId && !!titleField.text.trim()))
    function focusEditor() { titleField.forceActiveFocus() }

    function edit(row, project, planned) {
        taskId = row ? row.id : ""
        revision = row ? row.revision : 0
        titleField.text = row ? row.title : ""
        projectField.text = row ? row.project : project
        dateField.text = row ? row.planned : planned
        details.text = row ? row.details : ""
        checklist.text = row ? row.checklist : ""
        status = ""
        deleting = false
        initialDraft = currentDraft
        open()
    }
    function save() {
        if (composing || deleting) return
        const result = host.saveTask(taskId, revision, titleField.text, projectField.text, dateField.text.trim(), details.text, checklist.text)
        if (!result.ok) { status = result.error; return }
        committed()
        close()
    }
    function toggleCheck() {
        if (composing || deleting) return
        const source = checklist.text
        const cursor = checklist.cursorPosition
        const start = cursor === 0 ? 0 : source.lastIndexOf("\n", cursor - 1) + 1
        const prefix = source.slice(start, start + 6)
        if (prefix !== "- [ ] " && prefix !== "- [x] ") return
        checklist.remove(start + 3, start + 4)
        checklist.insert(start + 3, prefix === "- [ ] " ? "x" : " ")
        checklist.cursorPosition = cursor
        checklist.forceActiveFocus()
    }
    onOpened: titleField.forceActiveFocus()
    onClosed: {
        initialDraft = ""
        titleField.clear()
        projectField.clear()
        dateField.clear()
        details.clear()
        checklist.clear()
        status = ""
        deleting = false
    }
    background: Rectangle {
        color: panel.theme.window
        radius: panel.theme.radius
        border.color: panel.theme.tint
    }
    header: MallowLabel {
        theme: panel.theme
        heading: true
        padding: 10
        text: panel.title
    }
    contentItem: ScrollView {
        id: scroll
        contentWidth: availableWidth
        clip: true
        ColumnLayout {
            width: scroll.availableWidth
            spacing: 6
            MallowField {
                id: titleField
                objectName: "taskTitle"
                theme: panel.theme
                placeholderText: qsTr("할 일 제목")
                Accessible.name: placeholderText
                maximumLength: 160
                Layout.fillWidth: true
            }
            MallowField {
                id: projectField
                objectName: "taskProject"
                theme: panel.theme
                placeholderText: qsTr("프로젝트 (선택)")
                Accessible.name: placeholderText
                maximumLength: 80
                Layout.fillWidth: true
            }
            MallowField {
                id: dateField
                objectName: "taskDate"
                theme: panel.theme
                placeholderText: qsTr("예정일 YYYY-MM-DD (선택)")
                Accessible.name: placeholderText
                maximumLength: 10
                Layout.fillWidth: true
            }
            RowLayout {
                Layout.fillWidth: true
                MallowButton {
                    theme: panel.theme
                    Layout.fillWidth: true
                    text: qsTr("오늘")
                    enabled: !panel.composing
                    onClicked: dateField.text = panel.host.taskToday()
                }
                MallowButton {
                    theme: panel.theme
                    Layout.fillWidth: true
                    text: qsTr("내일")
                    enabled: !panel.composing
                    onClicked: dateField.text = panel.host.taskDateOffset(1)
                }
                MallowButton {
                    theme: panel.theme
                    Layout.fillWidth: true
                    text: qsTr("날짜 없음")
                    enabled: !panel.composing
                    onClicked: dateField.clear()
                }
            }
            MallowLabel {
                theme: panel.theme
                text: qsTr("메모")
                Layout.fillWidth: true
            }
            MallowTextArea {
                id: details
                theme: panel.theme
                objectName: "taskDetails"
                Accessible.name: qsTr("할 일 메모")
                Layout.fillWidth: true
                Layout.preferredHeight: 90
            }
            MallowLabel {
                theme: panel.theme
                text: qsTr("체크리스트 · 최대 32개 · 현재 줄 체크 전환")
                Layout.fillWidth: true
            }
            MallowTextArea {
                id: checklist
                theme: panel.theme
                objectName: "taskChecklist"
                placeholderText: qsTr("- [ ] 항목")
                Accessible.name: qsTr("체크리스트")
                Layout.fillWidth: true
                Layout.preferredHeight: Math.max(100, implicitHeight)
            }
            RowLayout {
                Layout.fillWidth: true
                MallowButton {
                    theme: panel.theme
                    text: qsTr("항목 추가")
                    Layout.fillWidth: true
                    enabled: !panel.composing && checklist.text.split("\n").length < 32
                    onClicked: {
                        checklist.insert(checklist.length, (checklist.length ? "\n" : "") + "- [ ] ")
                        checklist.cursorPosition = checklist.length
                        checklist.forceActiveFocus()
                    }
                }
                MallowButton {
                    theme: panel.theme
                    objectName: "taskToggleCheck"
                    text: qsTr("체크 전환")
                    Layout.fillWidth: true
                    enabled: !panel.composing
                    onClicked: panel.toggleCheck()
                }
            }
        }
    }
    footer: ColumnLayout {
        MallowLabel {
            theme: panel.theme
            Layout.fillWidth: true
            text: panel.status || (panel.deleting ? qsTr("영구 삭제합니다. 복원할 수 없습니다.") : "")
            visible: text.length > 0
            textFormat: Text.PlainText
        }
        RowLayout {
            Layout.fillWidth: true
            MallowButton {
                theme: panel.theme
                objectName: "taskCancel"
                text: panel.deleting ? qsTr("유지") : qsTr("취소")
                Layout.fillWidth: true
                enabled: !panel.composing
                onClicked: if (panel.deleting) panel.deleting = false; else panel.close()
            }
            MallowButton {
                theme: panel.theme
                text: panel.deleting ? qsTr("삭제 확인") : qsTr("삭제…")
                objectName: "taskDelete"
                visible: !!panel.taskId
                Layout.fillWidth: true
                enabled: !panel.composing
                onClicked: {
                    if (!panel.deleting) { panel.deleting = true; panel.status = ""; return }
                    const result = panel.host.removeTask(panel.taskId, panel.revision)
                    if (!result.ok) { panel.status = result.error; panel.deleting = false; return }
                    panel.committed()
                    panel.close()
                }
            }
            MallowButton {
                theme: panel.theme
                objectName: "taskSave"
                text: qsTr("저장")
                primary: true
                Layout.fillWidth: true
                visible: !panel.deleting
                enabled: !panel.composing
                onClicked: panel.save()
            }
        }
    }
}
