pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls

// Keep keyboard targets reachable when a sheet or desktop widget board scrolls.
// This observes focus; editors keep all of their own key and cursor handling.
ScrollView {
    id: view
    property int focusPadding: 6
    readonly property var flickable: contentItem && typeof contentItem.contentY === "number" ? contentItem : null
    readonly property var focusedItem: view.Window.window ? view.Window.window.activeFocusItem : null
    clip: true
    contentWidth: availableWidth
    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
    ScrollBar.vertical.policy: ScrollBar.AsNeeded

    function scheduleReveal() { Qt.callLater(view.ensureFocusVisible); }
    function scrollToTop() {
        if (!flickable) return;
        flickable.cancelFlick();
        flickable.contentY = flickable.originY;
    }
    function ensureFocusVisible() {
        const scroll = flickable;
        const focused = focusedItem;
        if (!visible || !scroll || scroll.height <= 0) return;
        const low = scroll.originY;
        const high = low + Math.max(0, scroll.contentHeight - scroll.height);
        const bounded = Math.max(low, Math.min(high, scroll.contentY));
        if (Math.abs(scroll.contentY - bounded) > 0.5) {
            scroll.cancelFlick();
            scroll.contentY = bounded;
        }
        if (!focused || !focused.visible) return;
        const canvas = scroll.contentItem;
        let ancestor = focused;
        while (ancestor && ancestor !== canvas) ancestor = ancestor.parent;
        // Ignore focus in another surface, in this view's scrollbar, or in its frame.
        if (ancestor !== canvas || focused === canvas) return;

        // Map the full rectangle: a scaled or rotated control's painted bounds
        // are not its untransformed height (e.g. an animated widget card).
        const position = focused.mapToItem(canvas, 0, 0, focused.width, focused.height);
        let top = position.y;
        let bottom = top + position.height;
        // A nested editor has its own scrolling. Reveal its visible viewport,
        // not the entire JSON document inside it, and leave its cursor alone.
        for (ancestor = focused.parent; ancestor && ancestor !== canvas; ancestor = ancestor.parent) {
            if (ancestor.clip && ancestor.height > 0) {
                const bounds = ancestor.mapToItem(canvas, 0, 0, ancestor.width, ancestor.height);
                top = Math.max(top, bounds.y);
                bottom = Math.min(bottom, bounds.y + bounds.height);
            }
        }
        if (!Number.isFinite(top) || !Number.isFinite(bottom) || bottom <= top) return;
        const inset = Math.max(0, Math.min(focusPadding, scroll.height / 4));
        let next = scroll.contentY;
        if (bottom - top > scroll.height - 2 * inset || top < next + inset)
            next = top - inset;
        else if (bottom > next + scroll.height - inset)
            next = bottom - scroll.height + inset;
        next = Math.max(low, Math.min(high, next));
        if (Math.abs(scroll.contentY - next) > 0.5) {
            scroll.cancelFlick();
            scroll.contentY = next;
        }
    }
    onFocusedItemChanged: scheduleReveal()
    onAvailableHeightChanged: scheduleReveal()
    onAvailableWidthChanged: scheduleReveal()
    onContentHeightChanged: scheduleReveal()
    onVisibleChanged: if (visible) scheduleReveal()
    onContentItemChanged: scheduleReveal()
    Component.onCompleted: scheduleReveal()
    Connections {
        target: view.focusedItem
        function onHeightChanged() { view.scheduleReveal(); }
        function onWidthChanged() { view.scheduleReveal(); }
        function onYChanged() { view.scheduleReveal(); }
        function onXChanged() { view.scheduleReveal(); }
        function onScaleChanged() { view.scheduleReveal(); }
        function onRotationChanged() { view.scheduleReveal(); }
        function onParentChanged() { view.scheduleReveal(); }
    }
    Binding {
        target: view.flickable
        property: "boundsBehavior"
        value: Flickable.StopAtBounds
        when: view.flickable !== null
    }
    Binding {
        target: view.flickable
        property: "flickableDirection"
        value: Flickable.VerticalFlick
        when: view.flickable !== null
    }
}
