// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls

ScrollView {
    id: view
    clip: true
    contentWidth: availableWidth
    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

    // Tab traversal and a moved block must both remain reachable in a short window.
    function revealFocus() {
        const target = view.Window.window?.activeFocusItem
        if (!target || !view.activeFocus || !view.visible || target === view) return
        const viewport = view.contentItem as Flickable
        if (!viewport) return
        const top = target.mapToItem(viewport, 0, 0).y
        const overflow = top + target.height - viewport.height
        if (top < 0) viewport.contentY += top
        else if (overflow > 0) viewport.contentY += overflow
    }
    function scrollBy(distance) {
        const area = view.contentItem as Flickable
        if (!area) return false
        const prior = area.contentY
        area.contentY = Math.max(0, Math.min(area.contentHeight - area.height, prior + distance))
        return area.contentY !== prior
    }
    function revealEdge(y) {
        const area = view.contentItem as Flickable
        if (area && (y < area.contentY || y > area.contentY + area.height))
            scrollBy(y - area.contentY - area.height / 2)
    }
    onAvailableHeightChanged: Qt.callLater(revealFocus)
    Connections {
        target: view.Window.window
        function onActiveFocusItemChanged() { Qt.callLater(view.revealFocus) }
    }
}
