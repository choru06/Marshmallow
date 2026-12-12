import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs as NativeDialogs
import Marshmallow.Kit 1.0
import "../../../companion-shell/ListSync.js" as ListSync

MallowWindow {
    id: root
    title: qsTr("마시멜로 레퍼런스")
    width: 1100
    height: 760
    minimumHeight: 540
    readonly property var boards: host.boardList
    readonly property var cards: host.boardCards
    property string selectedId: ""
    property string groupDraftScope: ""
    property string groupDraftBase: ""
    property string group: ""
    property string query: ""
    // A filter is a presentation policy, not deletion or a new board.
    property double filterRevision: 0
    onGroupChanged: filterRevision += 1
    onQueryChanged: filterRevision += 1
    property bool showInspector: true
    property bool moveVisible: false
    property bool dragging: false
    property real zoom: 0.75
    property var removal: ({})
    readonly property var selected: cards.find(c => c.id === selectedId) || ({})
    readonly property var groups: [...new Set(cards.map(c => c.groupName).filter(g => g))]
    // An immutable host snapshot owns its lazily populated search keys.
    readonly property var cardSearchIndex: ({rows:cards, keys:null})
    readonly property var visibleCards: filterCards(cards, group, query, cardSearchIndex)
    readonly property int selectedIndex: visibleCards.findIndex(c => c.id === selectedId)
    readonly property bool editable: host.boardAvailable && !host.boardBusy && !dragging
    readonly property bool wide: width >= 820
    readonly property bool groupDraftDirty: groupField.text !== groupDraftBase
    readonly property bool groupDraftConflict: groupDraftScope !== ""
        && groupDraftScope === groupScope(selected)
        && (selected.groupName || "") !== groupDraftBase
    readonly property bool groupApplyReady: editable && !!selected.id
        && groupDraftScope === groupScope(selected) && groupDraftDirty
        && !groupDraftConflict && !groupField.inputMethodComposing
    onSelectedChanged: syncGroupDraft()

    ListModel { id: cardModel }

    function cardSearchKey(value) {
        return value.normalize("NFC").toLocaleLowerCase().normalize("NFC")
    }
    function filterCards(rows, group, query, index) {
        const needle = cardSearchKey(query.trim())
        if (!needle) return rows.filter(card => !group || card.groupName === group)
        // A different observation (including a group rename) owns fresh keys.
        if (!index || index.rows !== rows) index = {rows:rows, keys:null}
        if (index.keys === null)
            index.keys = rows.map(card => cardSearchKey(card.name + " " + card.groupName))
        const keys = index.keys
        return rows.filter((card,i) => (!group || card.groupName === group) && keys[i].includes(needle))
    }

    function syncCards(model, rows, shownRows = rows) {
        const keys = []
        const values = Object.create(null)
        const shown = new Set(shownRows.map(card => card.id))
        for (const card of rows) {
            keys.push(card.id)
            // Primitive roles compare by value, including the QUrl string.
            // A position-only edit must not assign the image source again.
            values[card.id] = {cardRevision:card.revision, cardName:card.name,
                cardGroup:card.groupName, cardX:card.x, cardY:card.y,
                cardSize:card.size, cardSource:String(card.source),
                cardPresented:shown.has(card.id)}
        }
        ListSync.syncKeyed(model, "cardKey", keys, values)
    }

    function groupScope(row) {
        return row.id ? JSON.stringify([host.activeBoard, row.id]) : ""
    }
    function syncGroupDraft(force = false) {
        if (!groupField) return
        const scope = groupScope(selected)
        const value = selected.groupName || ""
        // Geometry and preview updates are independent of the group editor.
        // A new group observation must not overwrite an in-progress draft.
        if (force || scope !== groupDraftScope
                || (!groupField.inputMethodComposing && groupField.text === groupDraftBase)) {
            groupDraftScope = scope
            groupDraftBase = value
            if (groupField.text !== value) groupField.text = value
        }
    }
    function applyGroup() {
        if (!groupApplyReady) return false
        const row = selected
        const scope = groupScope(row)
        const value = groupField.text
        if (!edit(row, row.x, row.y, row.size, value)) return false
        if (groupScope(selected) === scope && groupField.text === value
                && !groupField.inputMethodComposing)
            syncGroupDraft(true)
        return true
    }
    function select(id) {
        selectedId = id
        syncGroupDraft()
    }
    function resetView() {
        selectedId = ""
        group = ""
        query = ""
        searchField.clear()
        moveVisible = false
        syncGroupDraft(true)
        zoom = 0.75
        viewport.contentX = 0
        viewport.contentY = 0
    }
    function setZoom(value) {
        const cx = (viewport.contentX + viewport.width/2)/zoom
        const cy = (viewport.contentY + viewport.height/2)/zoom
        zoom = Math.max(0.01, Math.min(2, value))
        viewport.contentX = Math.max(0, Math.min(viewport.contentWidth-viewport.width, cx*zoom-viewport.width/2))
        viewport.contentY = Math.max(0, Math.min(viewport.contentHeight-viewport.height, cy*zoom-viewport.height/2))
    }
    function fitGeometry(rows, width, height) {
        if (!rows.length || width <= 0 || height <= 0) return null
        const left = Math.min(...rows.map(c => c.x))
        const top = Math.min(...rows.map(c => c.y))
        const right = Math.max(...rows.map(c => c.x+c.size))
        const bottom = Math.max(...rows.map(c => c.y+c.size))
        const padding = Math.min(12, width/4, height/4)
        const scale = Math.max(0.01, Math.min(2,
            (width-2*padding)/Math.max(1,right-left),
            (height-2*padding)/Math.max(1,bottom-top)))
        const x = (left+right)*scale/2-width/2
        const y = (top+bottom)*scale/2-height/2
        return {zoom:scale,
            x:Math.max(0,Math.min(Math.max(0,4096*scale-width),x)),
            y:Math.max(0,Math.min(Math.max(0,4096*scale-height),y))}
    }
    function fitRows(rows) {
        if (dragging) return false
        const geometry = fitGeometry(rows, viewport.width, viewport.height)
        if (!geometry) return false
        viewport.cancelFlick()
        zoom = geometry.zoom
        viewport.contentX = geometry.x
        viewport.contentY = geometry.y
        return true
    }
    function fit() {
        return fitRows(visibleCards)
    }
    function fitSelected() {
        return selectedIndex >= 0 && fitRows([visibleCards[selectedIndex]])
    }
    function adjacentCard(step) {
        if (step !== -1 && step !== 1) return null
        const index = selectedIndex < 0
            ? (step > 0 ? 0 : visibleCards.length - 1) : selectedIndex + step
        return index >= 0 && index < visibleCards.length ? visibleCards[index] : null
    }
    function focusCard(step) {
        if (!editable) return false
        const card = adjacentCard(step)
        if (!card || !fitRows([card])) return false
        select(card.id)
        return true
    }
    // Keep the current zoom and reveal only the part of the board needed
    // by keyboard focus. For oversized cards, maximize the visible region.
    function focusRevealAxis(position, extent, viewportSize, start, span) {
        if (![position, extent, viewportSize, start, span].every(Number.isFinite)
                || viewportSize <= 0 || span <= 0 || extent < 0) return null
        const opposite = start + span - viewportSize
        const low = Math.min(start, opposite)
        const high = Math.max(start, opposite)
        return Math.max(0, Math.min(Math.max(0, extent-viewportSize),
            Math.max(low, Math.min(high, position))))
    }
    function focusedCardCurrent(card) {
        if (!card || !card.activeFocus || !card.visible || !card.enabled
                || dragging || card.contactActive) return false
        const row = card.row
        return !!row && visibleCards.some(r => r.id === row.id && r.revision === row.revision
            && r.x === row.x && r.y === row.y && r.size === row.size)
    }
    function revealFocusedCard(card) {
        if (!viewport || !focusedCardCurrent(card)) return false
        const generation = card.contactGeneration
        viewport.cancelFlick()
        if (!focusedCardCurrent(card) || card.contactGeneration !== generation) return false
        const row = card.row
        const scale = zoom
        const x = focusRevealAxis(viewport.contentX, viewport.contentWidth, viewport.width,
            row.x * scale, row.size * scale)
        const y = focusRevealAxis(viewport.contentY, viewport.contentHeight, viewport.height,
            row.y * scale, row.size * scale)
        if (x === null || y === null) return false
        if (viewport.contentX !== x) viewport.contentX = x
        if (!focusedCardCurrent(card) || card.contactGeneration !== generation || zoom !== scale) return false
        if (viewport.contentY !== y) viewport.contentY = y
        return true
    }
    function edit(row, x, y, size, groupName) {
        if (!editable || !row.id) return false
        return host.editBoardCard(row.id, row.revision, Math.max(0,Math.min(4096-size,x)),
                           Math.max(0,Math.min(4096-size,y)),size,groupName)
    }
    function resizeCard(delta) {
        if (!selected.id) return
        edit(selected, selected.x, selected.y, Math.max(120,Math.min(720,selected.size+delta)), selected.groupName)
    }
    function snapshots() {
        return visibleCards.map(c => ({id:c.id, revision:c.revision}))
    }
    function nudge(dx,dy) {
        if (moveVisible && visibleCards.length)
            host.arrangeBoard(host.activeBoard, snapshots(), "move", dx, dy)
        else if (selected.id) edit(selected, selected.x+dx, selected.y+dy, selected.size,selected.groupName)
    }
    function openLayout() {
        layoutDialog.board = host.activeBoard
        layoutDialog.cards = snapshots()
        layoutMode.currentIndex = 0
        layoutDialog.open()
    }
    onVisibleCardsChanged: {
        if (cardModel) syncCards(cardModel, cards, visibleCards)
        if (selectedId && !visibleCards.some(c => c.id === selectedId)) select("")
    }
    Component.onCompleted: {
        syncCards(cardModel, cards, visibleCards)
        syncGroupDraft()
        host.refreshBoard()
    }
    onActiveChanged: if (active && !dragging && !groupField.activeFocus && !importDialog.visible && !createDialog.visible && !removeDialog.visible && !renameDialog.visible && !layoutDialog.visible && !searchField.activeFocus) host.refreshBoard()
    Connections {
        target: root.host
        function onBoardChanged() {
            if (root.group && !root.groups.includes(root.group)) root.group = ""
            if (!root.visibleCards.some(c => c.id === root.selectedId)) root.select("")
            else root.syncGroupDraft()
        }
    }
    Shortcut {
        sequences: [StandardKey.Open]
        enabled: root.editable && !!root.host.activeBoard && !importDialog.visible && !createDialog.visible && !removeDialog.visible && !renameDialog.visible && !layoutDialog.visible
        onActivated: { importDialog.board = root.host.activeBoard; importDialog.open() }
    }
    Shortcut {
        sequence: "F5"
        enabled: root.editable && !createDialog.visible && !removeDialog.visible && !renameDialog.visible && !layoutDialog.visible
        onActivated: root.host.refreshBoard()
    }
    Shortcut {
        sequences: [StandardKey.Find]
        enabled: root.editable
        onActivated: searchField.forceActiveFocus()
    }
    Shortcut {
        sequences: [StandardKey.Undo]
        enabled: root.editable && root.host.canUndoLayout && !searchField.activeFocus && !groupField.activeFocus
                 && !layoutDialog.visible && !renameDialog.visible && !createDialog.visible && !removeDialog.visible
        onActivated: root.host.undoLayout()
    }
    Shortcut {
        sequences: [StandardKey.Redo]
        enabled: root.editable && root.host.canRedoLayout && !searchField.activeFocus && !groupField.activeFocus
                 && !layoutDialog.visible && !renameDialog.visible && !createDialog.visible && !removeDialog.visible
        onActivated: root.host.redoLayout()
    }
    Shortcut {
        sequence: "F"
        enabled: !root.dragging && root.selectedIndex >= 0
                 && !searchField.activeFocus && !groupField.activeFocus
                 && !importDialog.visible && !layoutDialog.visible && !renameDialog.visible
                 && !createDialog.visible && !removeDialog.visible
        onActivated: root.fitSelected()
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
        id: renameDialog
        parent: Overlay.overlay
        theme: root.theme
        width: Math.min(420, parent.width-24)
        property string board: ""
        property string previous: ""
        title: qsTr("보드 이름 바꾸기")
        confirmationText: qsTr("변경")
        contentItem: MallowField {
            id: renameField
            theme: root.theme
            maximumLength: 80
            Accessible.name: qsTr("새 보드 이름")
        }
        onAccepted: root.host.renameBoard(board, previous, renameField.text)
    }
    MallowConfirmDialog {
        id: layoutDialog
        parent: Overlay.overlay
        theme: root.theme
        width: Math.min(420, parent.width-24)
        property string board: ""
        property var cards: []
        title: qsTr("보이는 카드 배치")
        confirmationText: qsTr("배치")
        contentItem: ColumnLayout {
            MallowLabel {
                theme: root.theme
                Layout.fillWidth: true
                text: qsTr("%1개 카드를 이동합니다. 카드 크기와 이미지 원본은 유지됩니다.").arg(layoutDialog.cards.length)
            }
            ComboBox {
                id: layoutMode
                objectName: "boardLayoutMode"
                Layout.fillWidth: true
                Layout.minimumHeight: root.theme.target
                textRole: "label"
                valueRole: "value"
                model: [
                    {label:qsTr("격자 정리"), value:"grid"},
                    {label:qsTr("가로 배치"), value:"horizontal"},
                    {label:qsTr("세로 배치"), value:"vertical"},
                    {label:qsTr("왼쪽 맞춤"), value:"left"},
                    {label:qsTr("위쪽 맞춤"), value:"top"},
                    {label:qsTr("오른쪽 맞춤"), value:"right"},
                    {label:qsTr("아래쪽 맞춤"), value:"bottom"},
                    {label:qsTr("가로 중심 맞춤"), value:"center-x"},
                    {label:qsTr("세로 중심 맞춤"), value:"center-y"},
                    {label:qsTr("가로 균등 간격"), value:"distribute-x"},
                    {label:qsTr("세로 균등 간격"), value:"distribute-y"}
                ]
                Accessible.name: qsTr("배치 방법")
            }
            MallowLabel {
                theme: root.theme
                Layout.fillWidth: true
                visible: ["distribute-x", "distribute-y"].includes(layoutMode.currentValue)
                text: layoutDialog.cards.length < 3
                    ? qsTr("균등 간격은 카드 3개 이상이 필요합니다.")
                    : qsTr("현재 카드 범위 안에서 크기와 다른 축의 위치를 유지하며 간격을 맞춥니다. 공간이 부족하면 이동하지 않습니다.")
                wrapMode: Text.WordWrap
            }
        }
        onAccepted: {
            if (root.host.arrangeBoard(board, cards, layoutMode.currentValue, 0, 0))
                root.fit()
        }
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
                text: qsTr("이름")
                enabled: root.editable && !!root.host.activeBoard
                onClicked: {
                    const row = root.boards.find(b => b.id === root.host.activeBoard)
                    if (!row) return
                    renameDialog.board = row.id
                    renameDialog.previous = row.name
                    renameField.text = row.name
                    renameDialog.open()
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
                from: 0.01
                to: 2
                value: root.zoom
                enabled: !root.dragging
                onMoved: root.setZoom(value)
                Accessible.name: qsTr("보드 확대 축소")
            }
        }
        RowLayout {
            Layout.fillWidth: true
            MallowField {
                id: searchField
                objectName: "boardSearch"
                theme: root.theme
                Layout.fillWidth: true
                maximumLength: 128
                placeholderText: qsTr("파일명 · 그룹 검색")
                Accessible.name: placeholderText
                enabled: !root.dragging
                onTextEdited: if (!inputMethodComposing) root.query = text
                onInputMethodComposingChanged: if (!inputMethodComposing) root.query = text
            }
            MallowButton {
                theme: root.theme
                objectName: "boardLayout"
                text: qsTr("배치")
                enabled: root.editable && root.visibleCards.length > 1
                onClicked: root.openLayout()
            }
            MallowButton {
                theme: root.theme
                text: root.showInspector ? qsTr("집중") : qsTr("도구")
                checkable: true
                checked: !root.showInspector
                onClicked: root.showInspector = !root.showInspector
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
            columns: root.wide && root.showInspector ? 2 : 1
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
                DropArea {
                    z: 5
                    anchors.fill: parent
                    enabled: root.editable && !!root.host.activeBoard && root.cards.length < 64
                    onEntered: drag => {
                        if (!drag.hasUrls || drag.urls.length > 16 || !(drag.supportedActions & Qt.CopyAction))
                            drag.accepted = false
                        else drag.accept(Qt.CopyAction)
                    }
                    onDropped: drop => {
                        // Import only copies previews; never acknowledge a MoveAction.
                        if (drop.hasUrls && (drop.supportedActions & Qt.CopyAction)
                                && root.host.importBoardImages(root.host.activeBoard, Array.from(drop.urls)))
                            drop.accept(Qt.CopyAction)
                        else drop.accepted = false
                    }
                }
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
                            model: cardModel
                            ReferenceCard {
                                id: cardDelegate
                                required property string cardKey
                                required property real cardRevision
                                required property string cardName
                                required property string cardGroup
                                required property int cardX
                                required property int cardY
                                required property int cardSize
                                required property string cardSource
                                required property bool cardPresented
                                required property int index
                                objectName: "referenceCard" + index
                                // Up to 64 board-owned delegates are retained
                                // across search/group changes. Hidden cards
                                // own neither hit testing nor accessible focus.
                                visible: cardPresented
                                enabled: cardPresented
                                activeFocusOnTab: cardPresented
                                Accessible.ignored: !cardPresented
                                property double contactFilterRevision: -1
                                theme: root.theme
                                row: ({id:cardKey, revision:cardRevision, name:cardName,
                                    groupName:cardGroup, x:cardX, y:cardY, size:cardSize, source:cardSource})
                                canvas: boardCanvas
                                zoom: root.zoom
                                selected: root.selectedId === cardKey
                                editable: cardPresented && root.host.boardAvailable && !root.host.boardBusy
                                onPicked: if (cardPresented) root.select(cardKey)
                                onFocusEntered: root.revealFocusedCard(cardDelegate)
                                onDragChanged: active => {
                                    if (active) contactFilterRevision = root.filterRevision
                                    root.dragging = active
                                }
                                onMoved: (x,y) => {
                                    const snapshot = row
                                    const board = root.host.activeBoard
                                    const filter = contactFilterRevision
                                    Qt.callLater(() => {
                                        if (board === root.host.activeBoard && filter === root.filterRevision
                                                && root.visibleCards.some(card => card.id === snapshot.id))
                                            root.edit(snapshot,x,y,snapshot.size,snapshot.groupName)
                                    })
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
            ScrollView {
                id: inspectorScroll
                visible: root.showInspector
                Layout.fillWidth: !root.wide
                Layout.fillHeight: root.wide
                Layout.preferredWidth: root.wide ? 280 : -1
                Layout.preferredHeight: root.wide ? -1 : Math.min(190, inspector.implicitHeight)
                Layout.alignment: Qt.AlignTop
                contentWidth: availableWidth
                clip: true
                ColumnLayout {
                    id: inspector
                    width: inspectorScroll.availableWidth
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
                    MallowButton {
                        theme: root.theme
                        objectName: "boardPreviousCard"
                        text: "‹"
                        Accessible.name: qsTr("이전 카드 맞춤")
                        enabled: root.editable && !!root.adjacentCard(-1)
                        onClicked: root.focusCard(-1)
                    }
                    MallowButton {
                        theme: root.theme
                        objectName: "boardFitSelected"
                        Layout.fillWidth: true
                        text: qsTr("선택 맞춤")
                        Accessible.name: qsTr("선택 카드 화면에 맞춤 (F)")
                        enabled: !root.dragging && root.selectedIndex >= 0
                        onClicked: root.fitSelected()
                    }
                    MallowButton {
                        theme: root.theme
                        objectName: "boardNextCard"
                        text: "›"
                        Accessible.name: qsTr("다음 카드 맞춤")
                        enabled: root.editable && !!root.adjacentCard(1)
                        onClicked: root.focusCard(1)
                    }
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
                        Accessible.description: root.groupDraftConflict ? qsTr("다른 곳에서 그룹 이름이 변경되었습니다. 새로 읽은 이름을 확인하세요.") : ""
                        enabled: root.editable && !!root.selected.id
                        onAccepted: root.applyGroup()
                    }
                    MallowButton {
                        theme: root.theme
                        objectName: "boardApplyGroup"
                        text: qsTr("적용")
                        enabled: root.groupApplyReady
                        onClicked: root.applyGroup()
                    }
                }
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    visible: root.groupDraftConflict
                    text: qsTr("저장된 그룹 이름: %1. 입력 내용은 보존되었습니다. 저장된 이름을 다시 읽어 변경을 확인하세요.").arg(root.selected.groupName || qsTr("(그룹 없음)"))
                }
                MallowButton {
                    theme: root.theme
                    objectName: "boardResetGroupDraft"
                    Layout.fillWidth: true
                    visible: !!root.selected.id && (root.groupDraftDirty || root.groupDraftConflict)
                    enabled: root.editable && !groupField.inputMethodComposing
                    text: qsTr("저장된 그룹 이름으로 되돌리기")
                    onClicked: { root.syncGroupDraft(true); groupField.forceActiveFocus() }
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
                    MallowButton {
                        theme: root.theme
                        text: qsTr("함께 이동")
                        checkable: true
                        checked: root.moveVisible
                        enabled: root.editable && root.visibleCards.length > 1
                        onClicked: root.moveVisible = checked
                        Layout.fillWidth: true
                        Accessible.name: qsTr("보이는 카드 모두 이동")
                    }
                    MallowButton {
                        theme: root.theme
                        text: "↶"
                        Accessible.name: qsTr("배치 실행 취소")
                        enabled: root.editable && root.host.canUndoLayout
                        onClicked: root.host.undoLayout()
                    }
                    MallowButton {
                        theme: root.theme
                        text: "↷"
                        Accessible.name: qsTr("배치 다시 실행")
                        enabled: root.editable && root.host.canRedoLayout
                        onClicked: root.host.redoLayout()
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
                            enabled: root.editable && (root.moveVisible ? root.visibleCards.length > 0 : !!root.selected.id)
                            onClicked: root.nudge(modelData.x,modelData.y)
                        }
                    }
                }
                }
            }
        }
    }
}
