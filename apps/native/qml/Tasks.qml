import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowWindow {
    id: root
    title: qsTr("마시멜로 할 일")
    width: 900
    height: 720
    minimumHeight: 480
    property string mode: "inbox"
    property string project: ""
    property string today: host.taskToday()
    property string status: ""
    property var snapshot: ({rows: [], counts: ({}), projects: []})
    readonly property var modes: [{key:"inbox", name:qsTr("받은 편지함")}, {key:"today", name:qsTr("오늘")},
        {key:"upcoming", name:qsTr("예정")}, {key:"projects", name:qsTr("프로젝트")},
        {key:"done", name:qsTr("완료")}, {key:"all", name:qsTr("미완료 전체")}]
    readonly property bool wide: width >= 760
    function refresh() {
        debounce.stop()
        today = host.taskToday()
        let result = host.taskView(mode, project, search.text)
        if (result.ok && mode === "projects" && project && !result.value.projects.some(p => p.name === project)) {
            project = ""
            result = host.taskView(mode, project, search.text)
        }
        snapshot = result.ok ? result.value : {rows: [], counts: {}, projects: []}
        status = result.ok ? "" : result.error
    }
    function choose(key) {
        mode = key
        project = ""
        refresh()
    }
    function newTask() {
        if (!host.tasksAvailable || editor.visible) return
        editor.edit(null, mode === "projects" ? project : "", mode === "today" ? today : "")
    }
    function changeDone(row) {
        const result = host.completeTask(row.id, row.revision, !row.done)
        refresh()
        if (!result.ok) status = result.error
        else status = row.done ? qsTr("완료를 취소했습니다.") : qsTr("완료했습니다.")
    }
    Component.onCompleted: refresh()
    onActiveChanged: if (active && !editor.visible) refresh()
    Timer {
        id: debounce
        interval: 180
        onTriggered: root.refresh()
    }
    Timer {
        interval: 60000
        running: root.visible
        repeat: true
        onTriggered: if (root.today !== root.host.taskToday() && !editor.visible) root.refresh()
    }
    TaskEditor {
        id: editor
        parent: Overlay.overlay
        theme: root.theme
        host: root.host
        onCommitted: root.refresh()
    }
    Shortcut {
        sequence: StandardKey.New
        enabled: !editor.visible && root.host.tasksAvailable
        onActivated: root.newTask()
    }
    Shortcut {
        sequence: StandardKey.Find
        enabled: !editor.visible
        onActivated: search.forceActiveFocus()
    }
    Shortcut {
        sequence: "F5"
        enabled: !editor.visible
        onActivated: root.refresh()
    }
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 10
        spacing: 8
        RowLayout {
            Layout.fillWidth: true
            MallowLabel {
                theme: root.theme
                heading: true
                text: qsTr("할 일")
                Layout.fillWidth: true
            }
            MallowButton {
                theme: root.theme
                text: qsTr("새 할 일")
                objectName: "taskNew"
                primary: true
                enabled: root.host.tasksAvailable
                onClicked: root.newTask()
            }
        }
        GridLayout {
            columns: root.wide ? 2 : 1
            columnSpacing: 10
            rowSpacing: 8
            Layout.fillWidth: true
            Layout.fillHeight: true
            GridLayout {
                columns: root.wide ? 1 : 3
                Layout.fillWidth: true
                Layout.preferredWidth: root.wide ? 220 : -1
                Layout.alignment: Qt.AlignTop
                columnSpacing: 4
                rowSpacing: 4
                Repeater {
                    model: root.modes
                    MallowButton {
                        required property var modelData
                        theme: root.theme
                        Layout.fillWidth: true
                        Layout.preferredWidth: 48
                        objectName: "taskMode_" + modelData.key
                        text: (!root.wide && modelData.key === "inbox" ? qsTr("받은함")
                            : !root.wide && modelData.key === "all" ? qsTr("미완료") : modelData.name)
                            + " " + (root.snapshot.counts[modelData.key] || 0)
                        Accessible.name: modelData.name + " " + (root.snapshot.counts[modelData.key] || 0)
                        primary: root.mode === modelData.key
                        onClicked: root.choose(modelData.key)
                    }
                }
            }
            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: 6
                ComboBox {
                    id: projectFilter
                    objectName: "taskProjectFilter"
                    visible: root.mode === "projects"
                    Layout.fillWidth: true
                    Layout.minimumHeight: root.theme.target
                    model: [qsTr("모든 프로젝트")].concat(root.snapshot.projects.map(p => p.name))
                    currentIndex: Math.max(0, root.snapshot.projects.findIndex(p => p.name === root.project) + 1)
                    Accessible.name: qsTr("프로젝트 필터")
                    onActivated: index => {
                        root.project = index > 0 ? root.snapshot.projects[index-1].name : ""
                        root.refresh()
                    }
                }
                MallowField {
                    id: search
                    theme: root.theme
                    objectName: "taskSearch"
                    maximumLength: 120
                    placeholderText: qsTr("할 일 검색")
                    Accessible.name: placeholderText
                    Layout.fillWidth: true
                    onTextEdited: if (!inputMethodComposing) debounce.restart()
                    onInputMethodComposingChanged: if (!inputMethodComposing) debounce.restart()
                    onAccepted: if (!inputMethodComposing) root.refresh()
                }
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    text: root.status || (root.snapshot.rows.length ? qsTr("%1개 할 일").arg(root.snapshot.rows.length) : qsTr("할 일이 없습니다."))
                    textFormat: Text.PlainText
                    objectName: "taskStatus"
                }
                ListView {
                    id: tasks
                    objectName: "taskList"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    model: root.snapshot.rows
                    spacing: 4
                    ScrollBar.vertical: ScrollBar {}
                    delegate: RowLayout {
                        id: row
                        required property var modelData
                        required property int index
                        width: tasks.width
                        height: implicitHeight
                        spacing: 4
                        MallowButton {
                            theme: root.theme
                            objectName: "taskDone" + row.index
                            text: row.modelData.done ? "✓" : "○"
                            Accessible.name: row.modelData.done ? qsTr("완료 취소: %1").arg(row.modelData.title) : qsTr("완료: %1").arg(row.modelData.title)
                            onClicked: root.changeDone(row.modelData)
                        }
                        MallowButton {
                            theme: root.theme
                            id: editButton
                            objectName: "taskEdit" + row.index
                            Layout.fillWidth: true
                            Layout.minimumHeight: 64
                            text: row.modelData.title
                            Accessible.name: qsTr("할 일 수정: %1").arg(text)
                            contentItem: ColumnLayout {
                                spacing: 2
                                Text {
                                    text: row.modelData.title
                                    textFormat: Text.PlainText
                                    color: editButton.contentInk
                                    font.pixelSize: root.theme.body
                                    font.strikeout: row.modelData.done
                                    Layout.fillWidth: true
                                    elide: Text.ElideRight
                                }
                                Text {
                                    text: [row.modelData.project, row.modelData.planned && (row.modelData.planned < root.today && !row.modelData.done ? qsTr("지연 ") : "") + row.modelData.planned,
                                        row.modelData.total ? row.modelData.checked + "/" + row.modelData.total : ""].filter(v => v).join(" · ")
                                    textFormat: Text.PlainText
                                    color: editButton.secondaryContentInk
                                    font.pixelSize: root.theme.caption
                                    Layout.fillWidth: true
                                    elide: Text.ElideRight
                                }
                            }
                            onClicked: editor.edit(row.modelData, "", "")
                        }
                    }
                }
            }
        }
    }
}
