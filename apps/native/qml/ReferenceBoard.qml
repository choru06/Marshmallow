import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs as NativeDialogs
import Marshmallow.Kit 1.0

MallowWindow {
    id: root
    title: qsTr("마시멜로 레퍼런스")
    width: 1100
    height: 760
    minimumHeight: 540
    readonly property var boards: host.boardList
    readonly property var cards: host.boardCards
    property string selectedId: ""
    property string group: ""
    property bool dragging: false
    property real zoom: 0.75
    property var removal: ({})
    readonly property var selected: cards.find(c => c.id === selectedId) || ({})
    readonly property var groups: [...new Set(cards.map(c => c.groupName).filter(g => g))]
    readonly property var visibleCards: cards.filter(c => !group || c.groupName === group)
    readonly property bool editable: host.boardAvailable && !host.boardBusy && !dragging
    readonly property bool wide: width >= 820

    function select(id) {
        selectedId = id
        groupField.text = selected.groupName || ""
    }
    function resetView() {
        selectedId = ""
        group = ""
        groupField.clear()
        zoom = 0.75
        viewport.contentX = 0
        viewport.contentY = 0
    }
    function setZoom(value) {
        const cx = (viewport.contentX + viewport.width/2)/zoom
        const cy = (viewport.contentY + viewport.height/2)/zoom
        zoom = Math.max(0.15, Math.min(2, value))
        viewport.contentX = Math.max(0, Math.min(viewport.contentWidth-viewport.width, cx*zoom-viewport.width/2))
        viewport.contentY = Math.max(0, Math.min(viewport.contentHeight-viewport.height, cy*zoom-viewport.height/2))
    }
    function fit() {
        if (!visibleCards.length) return
        const left = Math.min(...visibleCards.map(c => c.x))
        const top = Math.min(...visibleCards.map(c => c.y))
        const right = Math.max(...visibleCards.map(c => c.x+c.size))
        const bottom = Math.max(...visibleCards.map(c => c.y+c.size))
        zoom = Math.max(0.15, Math.min(2, (viewport.width-24)/Math.max(1,right-left), (viewport.height-24)/Math.max(1,bottom-top)))
        viewport.contentX = Math.max(0, Math.min(viewport.contentWidth-viewport.width, left*zoom-12))
        viewport.contentY = Math.max(0, Math.min(viewport.contentHeight-viewport.height, top*zoom-12))
    }
    function edit(row, x, y, size, groupName) {
        if (!editable || !row.id) return
        if (host.editBoardCard(row.id, row.revision, Math.max(0,Math.min(4096-size,x)),
                           Math.max(0,Math.min(4096-size,y)),size,groupName) && selectedId === row.id)
            groupField.text = selected.groupName || ""
    }
    function resizeCard(delta) {
        if (!selected.id) return
        edit(selected, selected.x, selected.y, Math.max(120,Math.min(720,selected.size+delta)), selected.groupName)
    }
    function nudge(dx,dy) {
        if (selected.id) edit(selected, selected.x+dx, selected.y+dy, selected.size,selected.groupName)
    }
    Component.onCompleted: host.refreshBoard()
    onActiveChanged: if (active && !dragging && !groupField.activeFocus && !importDialog.visible && !createDialog.visible && !removeDialog.visible) host.refreshBoard()
    Connections {
        target: root.host
        function onBoardChanged() {
            if (root.group && !root.groups.includes(root.group)) root.group = ""
            if (!root.visibleCards.some(c => c.id === root.selectedId)) root.select("")
        }
    }
    Shortcut {
        sequence: StandardKey.Open
        enabled: root.editable && !!root.host.activeBoard && !importDialog.visible && !createDialog.visible && !removeDialog.visible
        onActivated: { importDialog.board = root.host.activeBoard; importDialog.open() }
    }
    Shortcut {
        sequence: "F5"
        enabled: root.editable && !createDialog.visible && !removeDialog.visible
        onActivated: root.host.refreshBoard()
    }
    NativeDialogs.FileDialog {
        id: importDialog
        property string board: ""
        title: qsTr("이미지 가져오기 · 최대 16개")
        fileMode: NativeDialogs.FileDialog.OpenFiles
        nameFilters: [qsTr("이미지 (*.png *.jpg *.jpeg *.webp)")]
        onAccepted: root.host.importBoardImages(board, Array.from(selectedFiles))
    }
    MallowConfirmDialog {
        id: createDialog
        parent: Overlay.overlay
        theme: root.theme
        width: Math.min(420, parent.width-24)
        title: qsTr("새 프로젝트 보드")
        confirmationText: qsTr("생성")
        contentItem: MallowField {
            id: boardName
            theme: root.theme
            objectName: "boardName"
            maximumLength: 80
            placeholderText: qsTr("보드 이름")
            Accessible.name: placeholderText
        }
        onAccepted: if (root.host.createBoard(boardName.text)) root.resetView()
    }
    MallowConfirmDialog {
        id: removeDialog
        parent: Overlay.overlay
        theme: root.theme
        width: Math.min(420, parent.width-24)
        title: qsTr("보드에서 제거")
        message: root.removal.card ? qsTr("선택한 카드의 저장된 미리보기를 제거합니다. 원본 파일은 변경하지 않습니다.")
            : qsTr("빈 보드를 삭제합니다.")
        confirmationText: qsTr("제거")
        onAccepted: {
            if (root.removal.board !== root.host.activeBoard) return
            if (root.removal.card) root.host.removeBoardCard(root.removal.card,root.removal.revision)
            else if (root.host.removeEmptyBoard(root.removal.board)) root.resetView()
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 10
        spacing: 6
        RowLayout {
            Layout.fillWidth: true
            MallowLabel { theme: root.theme; heading: true; text: qsTr("레퍼런스"); Layout.fillWidth: true; Layout.minimumWidth: 0; elide: Text.ElideRight; wrapMode: Text.NoWrap }
            MallowButton {
                theme: root.theme
                objectName: "boardNew"
                text: qsTr("새 보드")
                enabled: root.editable
                onClicked: { boardName.clear(); createDialog.open() }
            }
            MallowButton {
                theme: root.theme
                objectName: "boardImport"
                text: qsTr("이미지")
                primary: true
                enabled: root.editable && !!root.host.activeBoard && root.cards.length < 64
                onClicked: { importDialog.board = root.host.activeBoard; importDialog.open() }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            ComboBox {
                Layout.fillWidth: true
                Layout.minimumHeight: root.theme.target
                model: root.boards
                textRole: "name"
                valueRole: "id"
                currentIndex: root.boards.findIndex(b => b.id === root.host.activeBoard)
                enabled: root.editable && root.boards.length > 0
                Accessible.name: qsTr("프로젝트 보드")
                onActivated: index => {
                    if (root.host.selectBoard(root.boards[index].id)) root.resetView()
                }
            }
            MallowButton {
                theme: root.theme
                text: "×"
                Accessible.name: qsTr("빈 보드 삭제")
                enabled: root.editable && !!root.host.activeBoard && !root.cards.length
                onClicked: { root.removal = {board:root.host.activeBoard}; removeDialog.open() }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            ComboBox {
                Layout.fillWidth: true
                Layout.minimumWidth: 48
                Layout.minimumHeight: root.theme.target
                model: [qsTr("모든 그룹")].concat(root.groups)
                currentIndex: Math.max(0,root.groups.indexOf(root.group)+1)
                enabled: !root.dragging
                Accessible.name: qsTr("그룹 필터")
                onActivated: index => {
                    root.group = index > 0 ? root.groups[index-1] : ""
                    root.select("")
                }
            }
            MallowButton {
                theme: root.theme
                objectName: "boardFit"
                text: qsTr("맞춤")
                enabled: !root.dragging && root.visibleCards.length > 0
                onClicked: root.fit()
            }
            MallowLabel { theme: root.theme; text: Math.round(root.zoom*100) + "%" }
            Slider {
                objectName: "boardZoom"
                Layout.fillWidth: true
                Layout.minimumWidth: 48
                Layout.minimumHeight: root.theme.target
                from: 0.15
                to: 2
                value: root.zoom
                enabled: !root.dragging
                onMoved: root.setZoom(value)
                Accessible.name: qsTr("보드 확대 축소")
            }
        }
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            text: root.host.boardStatus || qsTr("%1 / %2 카드 · 빈 공간을 드래그해 이동").arg(root.visibleCards.length).arg(root.cards.length)
            textFormat: Text.PlainText
            maximumLineCount: 2
            elide: Text.ElideRight
        }
        GridLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            columns: root.wide ? 2 : 1
            columnSpacing: 8
            rowSpacing: 4
            Rectangle {
                color: root.theme.view
                radius: root.theme.radius
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.minimumHeight: 120
                Layout.preferredWidth: root.wide ? 780 : -1
                clip: true
                Flickable {
                    id: viewport
                    objectName: "boardViewport"
                    anchors.fill: parent
                    contentWidth: Math.max(width,4096*root.zoom)
                    contentHeight: Math.max(height,4096*root.zoom)
                    clip: true
                    interactive: !root.dragging
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.horizontal: ScrollBar {}
                    ScrollBar.vertical: ScrollBar {}
                    Item {
                        id: boardCanvas
                        width: viewport.contentWidth
                        height: viewport.contentHeight
                        Repeater {
                            model: root.visibleCards
                            ReferenceCard {
                                required property var modelData
                                required property int index
                                objectName: "referenceCard" + index
                                theme: root.theme
                                row: modelData
                                canvas: boardCanvas
                                zoom: root.zoom
                                selected: root.selectedId === modelData.id
                                editable: root.host.boardAvailable && !root.host.boardBusy
                                onPicked: root.select(modelData.id)
                                onDragChanged: active => root.dragging = active
                                onMoved: (x,y) => {
                                    const row = modelData
                                    Qt.callLater(() => root.edit(row,x,y,row.size,row.groupName))
                                }
                            }
                        }
                    }
                }
                MallowLabel {
                    anchors.centerIn: parent
                    width: parent.width-24
                    horizontalAlignment: Text.AlignHCenter
                    theme: root.theme
                    visible: !root.visibleCards.length
                    text: root.host.activeBoard ? qsTr("이미지를 가져오거나 다른 그룹을 선택하세요.") : qsTr("새 보드를 만들어 시작하세요.")
                }
            }
            ColumnLayout {
                Layout.fillWidth: true
                Layout.preferredWidth: root.wide ? 260 : -1
                Layout.alignment: Qt.AlignTop
                spacing: 4
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    text: root.selected.name || qsTr("카드 선택")
                    wrapMode: Text.NoWrap
                    elide: Text.ElideMiddle
                }
                RowLayout {
                    Layout.fillWidth: true
                    MallowField {
                        id: groupField
                        objectName: "boardGroup"
                        theme: root.theme
                        Layout.fillWidth: true
                        maximumLength: 80
                        placeholderText: qsTr("그룹 이름")
                        Accessible.name: placeholderText
                        enabled: root.editable && !!root.selected.id
                    }
                    MallowButton {
                        theme: root.theme
                        objectName: "boardApplyGroup"
                        text: qsTr("적용")
                        enabled: root.editable && !!root.selected.id && !groupField.inputMethodComposing
                        onClicked: root.edit(root.selected,root.selected.x,root.selected.y,root.selected.size,groupField.text)
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    MallowButton {
                        theme: root.theme
                        text: "−"
                        Accessible.name: qsTr("카드 축소")
                        enabled: root.editable && !!root.selected.id && root.selected.size > 120
                        onClicked: root.resizeCard(-40)
                    }
                    MallowLabel { theme: root.theme; Layout.fillWidth: true; text: root.selected.id ? root.selected.size + "px" : "—" }
                    MallowButton {
                        theme: root.theme
                        objectName: "boardGrow"
                        text: "+"
                        Accessible.name: qsTr("카드 확대")
                        enabled: root.editable && !!root.selected.id && root.selected.size < 720
                        onClicked: root.resizeCard(40)
                    }
                    MallowButton {
                        theme: root.theme
                        text: "×"
                        Accessible.name: qsTr("선택 카드 제거")
                        enabled: root.editable && !!root.selected.id
                        onClicked: {
                            root.removal = {board:root.host.activeBoard,card:root.selected.id,revision:root.selected.revision}
                            removeDialog.open()
                        }
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    Repeater {
                        model: [{s:"←",x:-16,y:0,n:qsTr("왼쪽")},{s:"↑",x:0,y:-16,n:qsTr("위")},{s:"↓",x:0,y:16,n:qsTr("아래")},{s:"→",x:16,y:0,n:qsTr("오른쪽")}]
                        MallowButton {
                            required property var modelData
                            theme: root.theme
                            Layout.fillWidth: true
                            text: modelData.s
                            Accessible.name: qsTr("카드 %1 이동").arg(modelData.n)
                            enabled: root.editable && !!root.selected.id
                            onClicked: root.nudge(modelData.x,modelData.y)
                        }
                    }
                }
            }
        }
    }
}
