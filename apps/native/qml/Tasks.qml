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
    property string viewError: ""
    property string snapshotScope: ""
    readonly property string currentScope: JSON.stringify([today,mode,project,search.text])
    readonly property bool viewReady: host.tasksAvailable && !viewError && snapshotScope === currentScope && !search.inputMethodComposing
    readonly property var displayedRows: viewError && snapshotScope !== currentScope ? [] : snapshot.rows
    property bool selecting: false
    property var selectedRows: ({})
    readonly property int selectedCount: Object.keys(selectedRows).length
    readonly property bool allVisibleSelected: selectedCount > 0 && selectedCount === snapshot.rows.filter(row => !row.done).length
    property var completionUndo: null
    property string expandedTask: ""
    property var snapshot: ({rows: [], counts: ({}), projects: []})
    readonly property var modes: [{key:"inbox", name:qsTr("받은 편지함")}, {key:"today", name:qsTr("오늘")},
        {key:"upcoming", name:qsTr("예정")}, {key:"projects", name:qsTr("프로젝트")},
        {key:"done", name:qsTr("완료")}, {key:"all", name:qsTr("미완료 전체")}]
    readonly property bool wide: width >= 760
    function refresh() {
        if (search.inputMethodComposing) return false
        debounce.stop()
        today = host.taskToday()
        let result = host.taskView(mode, project, search.text)
        if (result.ok && mode === "projects" && project && !result.value.projects.some(p => p.name === project)) {
            project = ""
            result = host.taskView(mode, project, search.text)
        }
        if (!result.ok) {
            // Keep the last complete observation. Only display its rows when
            // they still belong to this exact day/filter/query.
            viewError = result.error || qsTr("저장소를 확인하세요.")
            if (snapshotScope !== currentScope) {
                selectedRows = ({})
                expandedTask = ""
            }
            return false
        }
        snapshot = result.value
        snapshotScope = currentScope
        const retained = ({})
        for (const row of snapshot.rows) {
            if (selectedRows[row.id] === row.revision && !row.done) retained[row.id] = row.revision
        }
        selectedRows = retained
        viewError = ""
        status = ""
        return true
    }
    function choose(key) {
        selecting = false
        selectedRows = ({})
        expandedTask = ""
        mode = key
        project = ""
        refresh()
    }
    function creationDate() {
        return mode === "today" ? host.taskDateOffset(0) : mode === "upcoming" ? host.taskDateOffset(1) : ""
    }
    function toggleAllVisible() {
        if (!viewReady) return
        const next = ({})
        if (!allVisibleSelected) {
            for (const row of snapshot.rows) if (!row.done) next[row.id] = row.revision
        }
        selectedRows = next
    }
    function newTask() {
        if (!viewReady || editor.visible) return
        editor.edit(null, mode === "projects" ? project : "", creationDate())
    }
    function toggleSelection(row) {
        if (!viewReady || row.done) return
        const next = Object.assign({}, selectedRows)
        if (next[row.id] !== undefined) delete next[row.id]
        else next[row.id] = row.revision
        selectedRows = next
    }
    function selectionSnapshot() {
        return Object.keys(selectedRows).map(id => ({id:id, revision:selectedRows[id]}))
    }
    function scheduleSelected(planned, savedRows) {
        if (!viewReady) return
        const rows = savedRows || selectionSnapshot()
        const result = host.rescheduleTasks(rows, planned)
        refresh()
        if (result.ok) { selectedRows = ({}); selecting = false; status = qsTr("%1개 일정 변경").arg(result.value) }
        else status = result.error
    }
    function addQuick() {
        if (!viewReady || mode === "done" || !quickTitle.text.trim() || quickTitle.inputMethodComposing) return
        if (mode === "projects" && !project) return
        const planned = creationDate()
        const result = host.quickAddTask(quickTitle.text, mode === "projects" ? project : "", planned)
        if (!result.ok) { status = result.error; return }
        quickTitle.clear()
        refresh()
        status = qsTr("할 일을 추가했습니다.")
    }
    function changeDone(row) {
        if (!viewReady) return
        const result = host.completeTask(row.id, row.revision, !row.done)
        refresh()
        if (!result.ok) status = result.error
        else {
            completionUndo = {id:row.id, revision:row.revision + 1, done:row.done}
            status = row.done ? qsTr("완료를 취소했습니다.") : qsTr("완료했습니다.")
        }
    }
    function undoCompletion() {
        if (!viewReady || !completionUndo) return
        const previous = completionUndo
        completionUndo = null
        const result = host.completeTask(previous.id, previous.revision, previous.done)
        refresh()
        status = result.ok ? qsTr("완료 상태를 복구했습니다.") : result.error
    }
    function toggleItem(row, index) {
        if (!viewReady) return
        const result = host.toggleTaskItem(row.id, row.revision, index)
        refresh()
        status = result.ok ? qsTr("체크리스트를 변경했습니다.") : result.error
    }
    Component.onCompleted: refresh()
    onActiveChanged: if (active && !editor.visible && !scheduleDialog.visible) refresh()
    Timer {
        id: debounce
        interval: 180
        onTriggered: root.refresh()
    }
    Timer {
        interval: 60000
        running: root.visible
        repeat: true
        onTriggered: if (root.today !== root.host.taskToday() && !editor.visible && !scheduleDialog.visible) root.refresh()
    }
    onClosing: event => discardDraft.intercept(event)
    PlanningDiscardDialog {
        id: discardDraft
        parent: Overlay.overlay
        theme: root.theme
        ownerWindow: root
        editor: editor
    }
    TaskEditor {
        id: editor
        parent: Overlay.overlay
        theme: root.theme
        host: root.host
        onCommitted: { root.refresh(); root.status = qsTr("할 일 변경을 저장했습니다.") }
    }
    PlanningDateDialog {
        id: scheduleDialog
        property var savedRows: []
        parent: Overlay.overlay
        theme: root.theme
        width: Math.min(420, parent.width - 24)
        title: qsTr("선택한 할 일 날짜 변경")
        confirmationText: qsTr("변경")
        message: !root.host.validTaskDate(dateText.trim())
            ? qsTr("유효한 날짜를 YYYY-MM-DD 형식으로 입력하세요. 비우면 날짜 없음.")
            : qsTr("%1개 할 일 · 날짜 YYYY-MM-DD · 비우면 날짜 없음").arg(savedRows.length)
        fieldName: "taskBatchDate"
        fieldLabel: qsTr("선택한 할 일 예정일")
        dateAccepted: root.viewReady && savedRows.length > 0 && root.host.validTaskDate(dateText.trim())
        onAccepted: root.scheduleSelected(dateText.trim(), savedRows)
    }
    PlanningBackupDialog {
        id: backupDialog
        parent: Overlay.overlay
        theme: root.theme
        backup: root.host.planningBackup
        onRestored: root.refresh()
    }
    Shortcut {
        sequences: [StandardKey.New]
        enabled: !backupDialog.visible && !editor.visible && !scheduleDialog.visible && root.viewReady
        onActivated: root.newTask()
    }
    Shortcut {
        sequences: [StandardKey.Find]
        enabled: !backupDialog.visible && !editor.visible && !scheduleDialog.visible
        onActivated: search.forceActiveFocus()
    }
    Shortcut {
        sequence: "F5"
        enabled: !backupDialog.visible && !editor.visible && !scheduleDialog.visible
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
                objectName: "taskBackup"
                text: qsTr("백업")
                enabled: root.host.tasksAvailable
                onClicked: backupDialog.open()
            }
            MallowButton {
                theme: root.theme
                text: qsTr("새 할 일")
                objectName: "taskNew"
                primary: true
                enabled: root.viewReady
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
                            + (root.snapshotScope ? " " + (root.snapshot.counts[modelData.key] || 0) : " —")
                        Accessible.name: modelData.name + (root.snapshotScope ? " " + (root.snapshot.counts[modelData.key] || 0) : qsTr(" · 조회 전"))
                        Accessible.description: root.viewError && root.snapshotScope ? qsTr("마지막 정상 조회 기준") : ""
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
                RowLayout {
                    Layout.fillWidth: true
                    visible: root.mode !== "done"
                    MallowField {
                        id: quickTitle
                        objectName: "taskQuickTitle"
                        theme: root.theme
                        Layout.fillWidth: true
                        maximumLength: 160
                        placeholderText: root.mode === "projects" && !root.project ? qsTr("프로젝트 먼저 선택") : qsTr("할 일 바로 추가")
                        enabled: root.viewReady && (root.mode !== "projects" || !!root.project)
                        Accessible.name: placeholderText
                        onAccepted: root.addQuick()
                    }
                    MallowButton { theme: root.theme; text: "+"; Accessible.name: qsTr("할 일 바로 추가"); enabled: quickTitle.enabled && !!quickTitle.text.trim() && !quickTitle.inputMethodComposing; onClicked: root.addQuick() }
                    MallowButton {
                        theme: root.theme
                        objectName: "taskSelectMode"
                        text: root.selecting ? qsTr("취소") : qsTr("선택")
                        checkable: true
                        checked: root.selecting
                        enabled: root.viewReady || root.selecting
                        onClicked: { root.selecting = checked; root.selectedRows = ({}) }
                    }
                }
                GridLayout {
                    columns: root.wide ? 4 : 2
                    Layout.fillWidth: true
                    visible: root.selecting
                    MallowButton {
                        theme: root.theme
                        objectName: "taskSelectAll"
                        text: root.allVisibleSelected ? qsTr("전체 해제") : qsTr("전체 선택")
                        Accessible.name: text + qsTr(" · %1개 선택됨").arg(root.selectedCount)
                        Layout.fillWidth: true
                        enabled: root.viewReady && root.snapshot.rows.some(row => !row.done)
                        onClicked: root.toggleAllVisible()
                    }
                    MallowButton { theme: root.theme; text: qsTr("오늘"); Layout.fillWidth: true; enabled: root.viewReady && root.selectedCount > 0; onClicked: root.scheduleSelected(root.host.taskDateOffset(0)) }
                    MallowButton { theme: root.theme; text: qsTr("내일"); Layout.fillWidth: true; enabled: root.viewReady && root.selectedCount > 0; onClicked: root.scheduleSelected(root.host.taskDateOffset(1)) }
                    MallowButton { theme: root.theme; objectName: "taskBatchSchedule"; text: qsTr("날짜…"); Layout.fillWidth: true; enabled: root.viewReady && root.selectedCount > 0; onClicked: { scheduleDialog.savedRows = root.selectionSnapshot(); scheduleDialog.dateText = root.today; scheduleDialog.open() } }
                }
                MallowButton {
                    theme: root.theme
                    text: qsTr("최근 완료 변경 실행 취소")
                    Layout.fillWidth: true
                    visible: root.completionUndo !== null
                    enabled: root.viewReady
                    onClicked: root.undoCompletion()
                }
                RowLayout {
                    Layout.fillWidth: true
                    MallowLabel {
                        theme: root.theme
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: root.viewError
                            ? [root.status, qsTr("목록을 다시 읽지 못했습니다."),
                               root.snapshotScope === root.currentScope ? qsTr("이전 목록 유지") : "",
                               root.viewError].filter(value => value).join(" · ")
                            : !root.viewReady ? qsTr("목록 갱신 중…")
                            : root.selecting ? qsTr("%1개 선택됨").arg(root.selectedCount) + (root.status ? " · " + root.status : "")
                            : root.status || (root.snapshot.rows.length ? qsTr("%1개 할 일").arg(root.snapshot.rows.length) : qsTr("할 일이 없습니다."))
                        textFormat: Text.PlainText
                        wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                        Accessible.role: root.viewError ? Accessible.AlertMessage : Accessible.StaticText
                        objectName: "taskStatus"
                    }
                    MallowButton {
                        theme: root.theme
                        objectName: "taskRetryView"
                        text: qsTr("다시 읽기")
                        Accessible.name: qsTr("저장된 할 일 목록 다시 읽기")
                        visible: !!root.viewError
                        enabled: root.host.tasksAvailable && !search.inputMethodComposing
                        onClicked: if (root.refresh()) search.forceActiveFocus()
                    }
                }
                ListView {
                    id: tasks
                    objectName: "taskList"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    model: root.displayedRows
                    spacing: 4
                    ScrollBar.vertical: ScrollBar {}
                    delegate: ColumnLayout {
                        id: row
                        required property var modelData
                        required property int index
                        width: tasks.width
                        height: implicitHeight
                        spacing: 4
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 4
                        MallowButton {
                            theme: root.theme
                            objectName: "taskDone" + row.index
                            text: root.selecting ? (root.selectedRows[row.modelData.id] !== undefined ? "✓" : "□") : row.modelData.done ? "✓" : "○"
                            Accessible.name: root.selecting ? qsTr("선택: %1").arg(row.modelData.title) : row.modelData.done ? qsTr("완료 취소: %1").arg(row.modelData.title) : qsTr("완료: %1").arg(row.modelData.title)
                            enabled: root.viewReady && (!root.selecting || !row.modelData.done)
                            onClicked: root.selecting ? root.toggleSelection(row.modelData) : root.changeDone(row.modelData)
                        }
                        MallowButton {
                            theme: root.theme
                            id: editButton
                            objectName: "taskEdit" + row.index
                            enabled: root.viewReady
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
                            onClicked: if (root.viewReady) { if (root.selecting) root.toggleSelection(row.modelData); else editor.edit(row.modelData, "", "") }
                        }
                        MallowButton {
                            theme: root.theme
                            text: root.expandedTask === row.modelData.id ? "▴" : "▾"
                            Accessible.name: root.expandedTask === row.modelData.id ? qsTr("체크리스트 접기") : qsTr("체크리스트 펼치기")
                            visible: row.modelData.total > 0 && !root.selecting
                            onClicked: root.expandedTask = root.expandedTask === row.modelData.id ? "" : row.modelData.id
                        }
                        }
                        Repeater {
                            model: root.expandedTask === row.modelData.id && !root.selecting ? row.modelData.items : []
                            delegate: MallowButton {
                                required property var modelData
                                required property int index
                                theme: root.theme
                                Layout.fillWidth: true
                                text: (modelData.done ? "✓ " : "□ ") + modelData.title
                                Accessible.name: (modelData.done ? qsTr("체크 해제: ") : qsTr("체크 완료: ")) + modelData.title
                                enabled: root.viewReady
                                onClicked: root.toggleItem(row.modelData, index)
                            }
                        }
                    }
                }
            }
        }
    }
}
