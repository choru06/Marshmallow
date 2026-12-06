pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQml.Models

// Keep keyboard targets reachable when a sheet or desktop widget board scrolls.
// This observes focus; editors keep all of their own key and cursor handling.
ScrollView {
    id: view
    property int focusPadding: 6
    readonly property var flickable: contentItem && typeof contentItem.contentY === "number" ? contentItem : null
    readonly property var focusedItem: view.Window.window ? view.Window.window.activeFocusItem : null
    // Track only the focused descendant's path. Ancestor layout/transform
    // changes can move the painted target without changing its own geometry.
    // Exclude the content item: its position changes during ordinary scrolling.
    readonly property var focusPath: {
        const canvas = flickable ? flickable.contentItem : null;
        if (!canvas || !focusedItem) return [];
        const path = [];
        let item = focusedItem;
        while (item && item !== canvas) {
            path.push(item);
            item = item.parent;
        }
        return item === canvas ? path : [];
    }
    clip: true
    contentWidth: availableWidth
    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
    ScrollBar.vertical: ScrollBar {
        id: verticalBar
        policy: ScrollBar.AsNeeded
        onPressedChanged: if (pressed) view.suspendFocusFollowing()
    }
    // As in ToolPage, a deliberate scroll belongs to the user until focus
    // moves again. Live layout changes must not pull the viewport backwards.
    property bool followFocus: true
    function suspendFocusFollowing() {
        followFocus = false;
        revealPending = false;
    }
    function resumeFocusFollowing() {
        followFocus = true;
        const scroll = flickable;
        if (scroll && focusedItem) {
            let item = focusedItem;
            while (item && item !== scroll.contentItem) item = item.parent;
            if (item === scroll.contentItem && focusedItem !== item) scroll.cancelFlick();
        }
        scheduleReveal();
    }

    // A held control owns the pointer: the view neither flicks nor moves under
    // it until every holder has let go. Pages are covered with buttons and
    // rows, so a drag that starts at once still scrolls: only a slider, or a
    // press that stays put for a moment, takes the hold.
    property int interactionLocks: 0
    readonly property bool interactionLocked: interactionLocks > 0
    property bool holdLocked: false
    property bool revealPending: false
    function acquireScrollLock(immediate) {
        interactionLocks = Math.max(0, interactionLocks) + 1;
        if (holdLocked) return;
        if (immediate === true) lockHold();
        else if (!holdDelay.running && !(flickable && flickable.dragging)) holdDelay.restart();
    }
    function releaseScrollLock() {
        interactionLocks = Math.max(0, interactionLocks - 1);
        if (interactionLocks > 0) return;
        holdDelay.stop();
        holdLocked = false;
    }
    function lockHold() {
        holdDelay.stop();
        holdLocked = true;
        if (flickable) flickable.cancelFlick();
    }
    Timer {
        id: holdDelay
        interval: 160
        onTriggered: if (view.interactionLocks > 0 && !(view.flickable && view.flickable.dragging)) view.lockHold()
    }
    Connections {
        target: view.flickable
        function onDraggingChanged() {
            if (view.flickable.dragging) {
                holdDelay.stop();
                view.suspendFocusFollowing();
            }
        }
        function onMovementStarted() { view.suspendFocusFollowing(); }
    }
    onInteractionLockedChanged: {
        if (!interactionLocked && revealPending) {
            revealPending = false;
            scheduleReveal();
        }
    }

    function scheduleReveal() { Qt.callLater(view.ensureFocusVisible); }
    function scrollToTop() {
        if (!flickable) return;
        flickable.cancelFlick();
        followFocus = true;
        flickable.contentY = flickable.originY;
    }
    // Map all four corners explicitly for rotation and nested transforms.
    function verticalBounds(item, target) {
        const corners = [item.mapToItem(target, 0, 0),
                         item.mapToItem(target, item.width, 0),
                         item.mapToItem(target, 0, item.height),
                         item.mapToItem(target, item.width, item.height)];
        const ys = corners.map(point => point.y);
        return {top: Math.min(...ys), bottom: Math.max(...ys)};
    }
    function ensureFocusVisible() {
        const scroll = flickable;
        const focused = focusedItem;
        if (!visible || !scroll || scroll.height <= 0) return;
        if (interactionLocked) { revealPending = true; return; }
        const low = scroll.originY;
        const high = low + Math.max(0, scroll.contentHeight - scroll.height);
        const bounded = Math.max(low, Math.min(high, scroll.contentY));
        if (Math.abs(scroll.contentY - bounded) > 0.5) {
            scroll.cancelFlick();
            scroll.contentY = bounded;
        }
        // Always clamp after content shrinks, even when the user owns the
        // viewport; only automatic focus following is suspended.
        if (!followFocus || verticalBar.pressed || !focused || !focused.visible) return;
        const canvas = scroll.contentItem;
        let ancestor = focused;
        while (ancestor && ancestor !== canvas) ancestor = ancestor.parent;
        // Ignore focus in another surface, in this view's scrollbar, or in its frame.
        if (ancestor !== canvas || focused === canvas) return;

        // Map the full rectangle: a scaled or rotated control's painted bounds
        // are not its untransformed height (e.g. an animated widget card).
        const position = verticalBounds(focused, canvas);
        let top = position.top;
        let bottom = position.bottom;
        // A nested editor has its own scrolling. Reveal its visible viewport,
        // not the entire JSON document inside it, and leave its cursor alone.
        for (ancestor = focused.parent; ancestor && ancestor !== canvas; ancestor = ancestor.parent) {
            if (ancestor.clip && ancestor.height > 0) {
                const bounds = verticalBounds(ancestor, canvas);
                top = Math.max(top, bounds.top);
                bottom = Math.min(bottom, bounds.bottom);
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
    onFocusedItemChanged: resumeFocusFollowing()
    onAvailableHeightChanged: scheduleReveal()
    onAvailableWidthChanged: scheduleReveal()
    onContentHeightChanged: scheduleReveal()
    onVisibleChanged: if (visible) resumeFocusFollowing()
    onContentItemChanged: resumeFocusFollowing()
    Component.onCompleted: scheduleReveal()
    onFocusPathChanged: scheduleReveal()
    Instantiator {
        model: view.focusPath
        delegate: Connections {
            required property var modelData
            target: modelData
            function onHeightChanged() { view.scheduleReveal(); }
            function onWidthChanged() { view.scheduleReveal(); }
            function onYChanged() { view.scheduleReveal(); }
            function onXChanged() { view.scheduleReveal(); }
            function onScaleChanged() { view.scheduleReveal(); }
            function onRotationChanged() { view.scheduleReveal(); }
            function onTransformOriginChanged() { view.scheduleReveal(); }
            function onClipChanged() { view.scheduleReveal(); }
            function onVisibleChanged() { view.scheduleReveal(); }
        }
    }
    Binding {
        target: view.flickable
        property: "interactive"
        value: !view.holdLocked
        when: view.flickable !== null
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
