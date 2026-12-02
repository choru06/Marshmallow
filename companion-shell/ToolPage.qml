// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// A form stays reachable with a keyboard even on a short, rotated display.
Item {
    id: page
    default property alias contentData: contents.data
    readonly property alias scroller: scroll
    implicitHeight: Math.min(600, contents.implicitHeight)
    function revealFocusedItem() {
        const window = page.Window.window;
        const item = window ? window.activeFocusItem : null;
        if (!item || !item.visible || scroll.height <= 0) return;
        let ancestor = item;
        while (ancestor && ancestor !== contents) ancestor = ancestor.parent;
        if (!ancestor) return;
        const p = item.mapToItem(contents, 0, 0);
        let position = scroll.contentY;
        if (p.y < position) position = p.y - 6;
        else if (p.y + item.height > position + scroll.height)
            position = p.y + item.height - scroll.height + 6;
        scroll.contentY = Math.max(0, Math.min(Math.max(0, scroll.contentHeight - scroll.height), position));
    }
    function revealAfterLayout() {
        // Result visibility and wrapped labels can change geometry after focus
        // moves. Coalesce updates, then use the layout's final coordinates.
        Qt.callLater(page.revealFocusedItem);
    }
    data: [
        Flickable {
            id: scroll
            anchors.fill: parent
            contentWidth: width
            contentHeight: contents.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            flickableDirection: Flickable.VerticalFlick
            onContentHeightChanged: page.revealAfterLayout()
            onHeightChanged: page.revealAfterLayout()
            onWidthChanged: page.revealAfterLayout()
            ScrollIndicator.vertical: ScrollIndicator {}
            ColumnLayout {
                id: contents
                width: scroll.width
                spacing: 12
            }
        },
        Connections {
            target: page.Window.window
            function onActiveFocusItemChanged() {
                page.revealFocusedItem();
                page.revealAfterLayout();
            }
        }
    ]
}
