// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Marshmallow.Kit 1.0
import "../../companion-shell/ThemeCatalog.js" as Catalog
import "../../companion-shell/mallow-kit/LayoutOrder.js" as LayoutOrder

// Register trusted local components once. Only IDs cross the edit boundary.
ColumnLayout {
    id: stack
    required property var theme
    required property var blocks
    required property string title
    property bool editing: false
    readonly property var defaults: blocks.map(block => block.id)
    property var priorOrder: []
    spacing: theme.spacing[2]

    ListModel { id: rows }
    Component.onCompleted: {
        for (const id of LayoutOrder.resolve(defaults, [])) rows.append({ blockId: id })
    }
    function ids() {
        return Array.from({length: rows.count}, (_, i) => rows.get(i).blockId)
    }
    function restore(order) {
        LayoutOrder.resolve(defaults, order).forEach((id, to) => {
            const from = ids().indexOf(id)
            if (from !== to) rows.move(from, to, 1)
        })
    }
    // A pickup is only a preview. Reorder once on a valid drop, never on hover.
    property string lifted: ""
    readonly property string liftedTitle: blocks.find(block => block.id === lifted)?.title ?? ""
    property bool dragging: false
    property int slot: -1
    property var targetEdge: null
    property point pointer
    property real scrollRate: 0
    function lift(id, pointerDrag) {
        lifted = id
        dragging = pointerDrag
        slot = ids().indexOf(id)
        targetEdge = null
    }
    function clearPickup() {
        lifted = ""
        dragging = false
        scrollRate = 0
        targetEdge = null
    }
    function drop() {
        const order = ids()
        const from = order.indexOf(lifted)
        if (from < 0) return
        const to = targetEdge
            ? LayoutOrder.place(order, lifted, targetEdge.anchor, targetEdge.after).indexOf(lifted)
            : from
        clearPickup()
        // Preserve existing delegates, including a user's unfinished input.
        if (from !== to) rows.move(from, to, 1)
        Qt.callLater(focusRow, to)
    }
    function escapeEdit() {
        if (!lifted) return finish(false)
        const index = ids().indexOf(lifted)
        clearPickup()
        focusRow(index)
    }
    function focusRow(index) {
        if (!editing) return
        sections.itemAt(index)?.focusHandle()
        Qt.callLater(viewport.revealFocus)
    }
    function keyPreview(delta) {
        const from = ids().indexOf(lifted)
        slot = Math.max(0, Math.min(rows.count - 1, slot + delta))
        const item = sections.itemAt(slot)
        const after = slot > from
        targetEdge = slot === from ? null : {
            anchor: item.blockId, after: after, edge: item.y + (after ? item.height : 0)
        }
        if (!targetEdge) viewport.revealFocus()
        else viewport.revealEdge(targetEdge.edge)
    }
    function pointerPreview(point) {
        pointer = point
        const local = viewport.mapFromItem(null, point.x, point.y)
        if (!viewport.contains(local)) {
            targetEdge = null
            scrollRate = 0
            return
        }
        const margin = Math.min(theme.target, viewport.height / 2)
        scrollRate = (Math.max(0, local.y - viewport.height + margin)
                      - Math.max(0, margin - local.y)) / margin
        const y = page.mapFromItem(null, point.x, point.y).y
        const measured = ids().map((id, i) => {
            const item = sections.itemAt(i)
            return {id: id, top: item.y, height: item.height}
        })
        targetEdge = LayoutOrder.targetAt(measured, y, lifted)
    }
    FrameAnimation {
        running: stack.dragging && stack.scrollRate !== 0
        onTriggered: {
            if (viewport.scrollBy(stack.scrollRate * viewport.height * frameTime))
                stack.pointerPreview(stack.pointer)
            else stack.scrollRate = 0
        }
    }
    Connections {
        target: stack.Window.window
        function onActiveChanged() {
            if (!stack.Window.window?.active) stack.clearPickup()
        }
        function onWidthChanged() { if (stack.lifted) stack.clearPickup() }
        function onHeightChanged() { if (stack.lifted) stack.clearPickup() }
    }
    function finish(apply) {
        clearPickup()
        if (!apply) restore(priorOrder)
        editing = false
        edit.forceActiveFocus(Qt.TabFocusReason)
    }

    RowLayout {
        visible: !stack.editing
        Layout.fillWidth: true
        MallowLabel {
            theme: stack.theme
            heading: true
            text: stack.title
            Layout.fillWidth: true
        }
        MallowButton {
            id: edit
            objectName: "editLayout"
            theme: stack.theme
            text: qsTr("배치 편집")
            plain: true
            onClicked: {
                stack.priorOrder = stack.ids()
                stack.editing = true
                Qt.callLater(stack.focusRow, 0)
            }
        }
    }
    RowLayout {
        visible: stack.editing
        Layout.fillWidth: true
        MallowButton {
            objectName: "cancelLayout"
            theme: stack.theme
            text: qsTr("취소")
            plain: true
            onClicked: stack.finish(false)
        }
        MallowButton {
            objectName: "resetLayout"
            theme: stack.theme
            text: qsTr("기본 배치")
            plain: true
            Layout.fillWidth: true
            onClicked: {
                stack.clearPickup()
                stack.restore(stack.defaults)
            }
        }
        MallowButton {
            objectName: "applyLayout"
            theme: stack.theme
            text: qsTr("완료")
            primary: true
            onClicked: stack.finish(true)
        }
    }
    MallowLabel {
        theme: stack.theme
        visible: stack.editing
        text: stack.lifted && !stack.dragging
            ? qsTr("%1 · %2번째. 위아래 키로 고르고 Enter로 놓으세요.").arg(stack.liftedTitle).arg(stack.slot + 1)
            : qsTr("‘이동’을 끌어 원하는 곳에 놓으세요. 창을 닫으면 초기화됩니다.")
        color: theme.muted
        font.pixelSize: theme.caption
        Layout.fillWidth: true
    }
    StarterScroll {
        id: viewport
        objectName: "editorViewport"
        Layout.fillWidth: true
        Layout.fillHeight: true
        Item {
            id: page
            width: viewport.availableWidth
            implicitHeight: column.implicitHeight
            ColumnLayout {
                id: column
                width: page.width
                spacing: stack.theme.spacing[4]
                Repeater {
                    id: sections
                    model: rows
                    delegate: ColumnLayout {
                        id: row
                        required property int index
                        required property string blockId
                        readonly property var block: stack.blocks.find(b => b.id === blockId)
                        objectName: "block-" + blockId
                        onYChanged: if (stack.editing && !stack.lifted) Qt.callLater(viewport.revealFocus)
                        Layout.fillWidth: true
                        spacing: stack.theme.spacing[1]
                        function focusHandle() { handle.forceActiveFocus(Qt.TabFocusReason) }
                        RowLayout {
                            Layout.fillWidth: true
                            MallowLabel {
                                theme: stack.theme
                                text: row.block.title
                                font.bold: true
                                Layout.fillWidth: true
                            }
                            MallowButton {
                                id: handle
                                readonly property bool picked: stack.lifted === row.blockId
                                objectName: "handle-" + row.blockId
                                theme: stack.theme
                                text: picked ? qsTr("놓기") : qsTr("이동")
                                checked: picked
                                visible: stack.editing
                                Accessible.name: qsTr("%1 %2").arg(row.block.title).arg(text)
                                Accessible.description: picked && !stack.dragging
                                    ? qsTr("%1번째 위치. 위아래 키로 위치를 고르세요.").arg(stack.slot + 1)
                                    : qsTr("끌어 놓거나 Enter를 눌러 이동하세요.")
                                onClicked: {
                                    if (!stack.dragging) {
                                        if (picked) stack.drop()
                                        else stack.lift(row.blockId, false)
                                    }
                                }
                                onActiveFocusChanged: {
                                    if (!activeFocus && picked && !stack.dragging) stack.clearPickup()
                                }
                                Keys.onUpPressed: event => {
                                    event.accepted = picked && !stack.dragging
                                    if (event.accepted) stack.keyPreview(-1)
                                }
                                Keys.onDownPressed: event => {
                                    event.accepted = picked && !stack.dragging
                                    if (event.accepted) stack.keyPreview(1)
                                }
                                DragHandler {
                                    target: null
                                    grabPermissions: PointerHandler.CanTakeOverFromAnything
                                    onGrabChanged: (transition, point) => {
                                        if (transition === PointerDevice.GrabExclusive) {
                                            handle.forceActiveFocus(Qt.MouseFocusReason)
                                            stack.lift(row.blockId, true)
                                            stack.pointerPreview(point.scenePosition)
                                        } else if (handle.picked && stack.dragging) {
                                            if (transition === PointerDevice.UngrabExclusive) {
                                                stack.pointerPreview(point.scenePosition)
                                                stack.drop()
                                            } else if (transition === PointerDevice.CancelGrabExclusive) {
                                                stack.clearPickup()
                                            }
                                        }
                                    }
                                    onCentroidChanged: {
                                        if (active && handle.picked && stack.dragging)
                                            stack.pointerPreview(centroid.scenePosition)
                                    }
                                }
                            }
                        }
                        Loader {
                            enabled: !stack.editing
                            sourceComponent: row.block.body
                            Layout.fillWidth: true
                        }
                    }
                }
            }
            Rectangle {
                objectName: "dropIndicator"
                visible: stack.targetEdge !== null
                width: parent.width
                height: Catalog.controlStroke(stack.theme.spacing, true)
                // A partially clipped row can be a valid destination. Pin its
                // cue to the viewport edge while the page scrolls underneath.
                readonly property Flickable area: viewport.contentItem as Flickable
                readonly property real topEdge: area?.contentY ?? 0
                readonly property real bottomEdge: Math.min(page.height, topEdge + viewport.availableHeight)
                y: Math.max(topEdge, Math.min(bottomEdge - height, (stack.targetEdge?.edge ?? 0) - height / 2))
                color: stack.theme.accent
                Accessible.ignored: true
            }
            MallowLabel {
                visible: stack.dragging
                theme: stack.theme
                readonly property point local: page.mapFromItem(null, stack.pointer.x, stack.pointer.y)
                text: stack.liftedTitle
                color: theme.onAccent
                font.bold: true
                x: Math.max(0, Math.min(page.width - width, local.x - width - theme.spacing[2]))
                y: local.y - height / 2
                padding: theme.spacing[1]
                background: MallowCard {
                    theme: stack.theme
                    color: theme.accent
                    preserveContentColor: true
                }
                Accessible.ignored: true
            }
        }
    }
}
