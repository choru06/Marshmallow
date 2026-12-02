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
    data: [
        Flickable {
            id: scroll
            anchors.fill: parent
            contentWidth: width
            contentHeight: contents.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            flickableDirection: Flickable.VerticalFlick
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
                const item = page.Window.window.activeFocusItem;
                if (!item) return;
                let ancestor = item;
                while (ancestor && ancestor !== contents) ancestor = ancestor.parent;
                if (!ancestor) return;
                const p = item.mapToItem(contents, 0, 0);
                if (p.y < scroll.contentY) scroll.contentY = Math.max(0, p.y - 6);
                else if (p.y + item.height > scroll.contentY + scroll.height)
                    scroll.contentY = Math.min(Math.max(0, scroll.contentHeight - scroll.height), p.y + item.height - scroll.height + 6);
            }
        }
    ]
}
