import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowWindow {
    id: root
    title: qsTr("마시멜로 메모")
    width: 840
    height: 620
    property var entries: []
    property bool trashView: false
    property bool selected: false
    property string noteId: ""
    property double revision: 0
    property bool noteTrashed: false
    property string originalTitle: ""
    property string originalBody: ""
    property string statusText: host.notesStatus
    property bool navigating: false
    property bool closeConfirmed: false
    readonly property bool composing: titleField.inputMethodComposing || editor.inputMethodComposing
    readonly property bool dirty: selected && !noteTrashed &&
        (composing || titleField.text !== originalTitle || editor.text !== originalBody)

    function refresh() {
        const result = host.listNotes(searchField.text, trashView)
        if (result.ok) entries = result.value
        else statusText = result.error
    }
    function fill(note) {
        navigating = true
        noteId = note.id
        revision = note.revision
        noteTrashed = !!note.trashed
        originalTitle = note.title
        originalBody = note.body
        titleField.text = note.title
        editor.text = note.body
        selected = true
        pane.detailSelected = true
        navigating = false
    }
    function selectNote(id) {
        if (dirty) {
            statusText = qsTr("먼저 편집한 메모를 저장하거나 변경을 취소하세요.")
            return
        }
        const result = host.readNote(id)
        if (result.ok) {
            fill(result.value)
            statusText = ""
        } else statusText = result.error
    }
    function newNote() {
        if (dirty) {
            statusText = qsTr("먼저 편집한 메모를 저장하거나 변경을 취소하세요.")
            return
        }
        trashView = false
        fill({id:"", revision:0, title:"", body:"", trashed:0})
        statusText = qsTr("새 메모입니다. 저장을 눌러 보관하세요.")
        refresh()
        titleField.forceActiveFocus()
    }
    function save(asCopy = false) {
        if (!selected || noteTrashed || titleField.inputMethodComposing || editor.inputMethodComposing) {
            statusText = qsTr("입력 중인 글자를 먼저 확정하세요.")
            return
        }
        const result = host.saveNote(asCopy ? "" : noteId, asCopy ? 0 : revision, titleField.text, editor.text)
        if (!result.ok) {
            statusText = result.error
            return
        }
        // Do not reassign the editor text after saving; keep selection/cursor.
        noteId = result.value.id
        revision = result.value.revision
        originalTitle = result.value.title
        originalBody = result.value.body
        statusText = asCopy ? qsTr("별도 메모로 저장했습니다.") : qsTr("저장했습니다.")
        refresh()
    }
    function discard() {
        if (composing) {
            statusText = qsTr("입력 중인 글자를 먼저 확정하세요.")
            return
        }
        titleField.text = originalTitle
        editor.text = originalBody
        statusText = qsTr("저장하지 않은 변경을 취소했습니다.")
    }
    function setTrash(trashed) {
        if (!selected || !noteId || dirty) return
        const result = host.trashNote(noteId, revision, trashed)
        if (!result.ok) {
            statusText = result.error
            return
        }
        fill(result.value)
        trashView = trashed
        statusText = trashed ? qsTr("휴지통에 보관했습니다.") : qsTr("메모를 복원했습니다.")
        refresh()
    }

    Component.onCompleted: refresh()
    onClosing: function(event) {
        if (dirty && !closeConfirmed) {
            event.accepted = false
            closeDialog.open()
        }
    }
    MallowConfirmDialog {
        id: closeDialog
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(420, parent.width - 32)
        theme: root.theme
        title: qsTr("저장하지 않은 메모")
        message: qsTr("창을 닫으면 저장하지 않은 편집 내용이 사라집니다.")
        confirmationText: qsTr("저장하지 않고 닫기")
        onAccepted: {
            root.closeConfirmed = true
            root.close()
        }
    }
    MallowConfirmDialog {
        id: trashDialog
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(420, parent.width - 32)
        theme: root.theme
        title: qsTr("메모를 휴지통으로 이동할까요?")
        message: qsTr("휴지통에서 언제든지 복원할 수 있습니다.")
        confirmationText: qsTr("이동")
        onAccepted: root.setTrash(true)
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 12
        spacing: 8
        RowLayout {
            Layout.fillWidth: true
            MallowButton {
                theme: root.theme
                objectName: "backToNotes"
                text: qsTr("뒤로")
                visible: pane.compact && pane.detailSelected
                enabled: !root.dirty
                onClicked: pane.detailSelected = false
            }
            MallowLabel {
                theme: root.theme
                heading: true
                text: qsTr("메모")
                Layout.fillWidth: true
            }
            MallowButton {
                theme: root.theme
                objectName: "newNote"
                text: qsTr("새 메모")
                primary: true
                enabled: root.host.notesAvailable && !root.dirty
                onClicked: root.newNote()
            }
        }
        MallowAdaptivePane {
            id: pane
            theme: root.theme
            Layout.fillWidth: true
            Layout.fillHeight: true
            navigation: [
                MallowCard {
                    theme: root.theme
                    anchors.fill: parent
                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 8
                        spacing: 8
                        MallowTabBar {
                            theme: root.theme
                            Layout.fillWidth: true
                            currentIndex: root.trashView ? 1 : 0
                            onCurrentIndexChanged: {
                                if (root.navigating) return
                                root.trashView = currentIndex === 1
                                root.refresh()
                            }
                            MallowTabButton { theme: root.theme; text: qsTr("메모"); objectName: "notesTab" }
                            MallowTabButton { theme: root.theme; text: qsTr("휴지통"); objectName: "trashTab" }
                        }
                        MallowField {
                            id: searchField
                            theme: root.theme
                            placeholderText: qsTr("제목 검색")
                            Accessible.name: qsTr("메모 제목 검색")
                            objectName: "noteSearch"
                            maximumLength: 120
                            Layout.fillWidth: true
                            onTextEdited: root.refresh()
                        }
                        ListView {
                            id: list
                            objectName: "notesList"
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            clip: true
                            spacing: 4
                            model: root.entries
                            ScrollBar.vertical: ScrollBar {}
                            delegate: MallowButton {
                                required property var modelData
                                theme: root.theme
                                width: ListView.view.width
                                objectName: "note_" + modelData.id
                                text: modelData.title || qsTr("제목 없음")
                                primary: root.selected && root.noteId === modelData.id
                                enabled: !root.dirty
                                onClicked: root.selectNote(modelData.id)
                            }
                        }
                        MallowLabel {
                            theme: root.theme
                            Layout.fillWidth: true
                            visible: root.entries.length === 0
                            text: root.trashView ? qsTr("휴지통이 비어 있습니다.") : qsTr("메모가 없습니다.")
                        }
                        MallowButton {
                            theme: root.theme
                            text: qsTr("목록 새로고침")
                            Layout.fillWidth: true
                            onClicked: root.refresh()
                        }
                    }
                }
            ]
            detail: [
                MallowCard {
                    theme: root.theme
                    anchors.fill: parent
                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 12
                        spacing: 8
                        MallowLabel {
                            theme: root.theme
                            text: qsTr("메모를 선택하거나 새 메모를 만드세요.")
                            Layout.fillWidth: true
                            visible: !root.selected
                        }
                        MallowField {
                            id: titleField
                            theme: root.theme
                            objectName: "noteTitle"
                            visible: root.selected
                            readOnly: root.noteTrashed
                            maximumLength: 120
                            placeholderText: qsTr("제목")
                            Accessible.name: qsTr("메모 제목")
                            Layout.fillWidth: true
                        }
                        ScrollView {
                            visible: root.selected
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            contentWidth: availableWidth
                            clip: true
                            MallowTextArea {
                                id: editor
                                theme: root.theme
                                objectName: "noteBody"
                                readOnly: root.noteTrashed
                                placeholderText: qsTr("여기에 기록하세요")
                                Accessible.name: qsTr("메모 본문")
                            }
                        }
                        MallowLabel {
                            theme: root.theme
                            visible: root.selected
                            Layout.fillWidth: true
                            text: root.dirty ? qsTr("저장하지 않은 변경") : root.noteTrashed ? qsTr("휴지통의 메모") : qsTr("저장 상태 확인")
                        }
                        RowLayout {
                            visible: root.selected && !root.noteTrashed
                            Layout.fillWidth: true
                            MallowButton {
                                theme: root.theme
                                objectName: "discardNote"
                                text: qsTr("변경 취소")
                                enabled: root.dirty && !root.composing
                                Layout.fillWidth: true
                                onClicked: root.discard()
                            }
                            MallowButton {
                                theme: root.theme
                                objectName: "saveNote"
                                text: qsTr("저장")
                                primary: true
                                enabled: root.host.notesAvailable && !root.composing && (root.dirty || !root.noteId)
                                Layout.fillWidth: true
                                onClicked: root.save()
                            }
                        }
                        MallowButton {
                            theme: root.theme
                            objectName: "saveCopy"
                            visible: root.selected && !root.noteTrashed && root.noteId.length > 0 && root.dirty
                            enabled: root.host.notesAvailable && !root.composing
                            text: qsTr("복사본으로 저장")
                            Layout.fillWidth: true
                            onClicked: root.save(true)
                        }
                        MallowButton {
                            theme: root.theme
                            objectName: "moveTrash"
                            visible: root.selected && root.noteId.length > 0 && !root.noteTrashed
                            enabled: !root.dirty
                            text: qsTr("휴지통으로 이동")
                            Layout.fillWidth: true
                            onClicked: trashDialog.open()
                        }
                        MallowButton {
                            theme: root.theme
                            objectName: "restoreNote"
                            visible: root.selected && root.noteTrashed
                            text: qsTr("복원")
                            Layout.fillWidth: true
                            onClicked: root.setTrash(false)
                        }
                    }
                }
            ]
        }
        MallowLabel {
            theme: root.theme
            objectName: "noteStatus"
            Layout.fillWidth: true
            text: root.statusText
            textFormat: Text.PlainText
            visible: text.length > 0
        }
    }
}
