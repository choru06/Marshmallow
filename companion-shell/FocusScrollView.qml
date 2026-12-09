pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQml.Models
import "FocusGeometry.js" as Geometry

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
        revealCaret = false;
        revealPending = false;
        alignTallOnReveal = false;
    }
    property bool alignTallOnReveal: false
    property bool revealCaret: false
    function resumeFocusFollowing(editing) {
        followFocus = true;
        revealCaret = editing === true;
        alignTallOnReveal = !revealCaret;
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

    function scheduleReveal() {
        if (visible && revealTimer) revealTimer.restart();
    }
    Timer { id: revealTimer; interval: 0; onTriggered: view.ensureFocusVisible() }
    function scrollToTop() {
        if (!flickable) return;
        flickable.cancelFlick();
        followFocus = true;
        revealCaret = false;
        alignTallOnReveal = false;
        revealTimer.stop();
        flickable.contentY = flickable.originY;
    }
    function ensureFocusVisible() {
        const scroll = flickable;
        if (!visible || !scroll || scroll.height <= 0) return;
        if (interactionLocked) { revealPending = true; return; }
        const bounds = followFocus && !verticalBar.pressed
            ? (revealCaret ? Geometry.editBounds(focusedItem, scroll.contentItem)
                           : Geometry.visibleBounds(focusedItem, scroll.contentItem)) : null;
        const next = Geometry.reveal(scroll.contentY, scroll.originY, scroll.contentHeight,
            scroll.height, bounds ? bounds.top : NaN, bounds ? bounds.bottom : NaN,
            focusPadding, alignTallOnReveal);
        alignTallOnReveal = false;
        if (Math.abs(scroll.contentY - next) > 0.5) {
            scroll.cancelFlick();
            scroll.contentY = next;
        }
    }
    // An explicit edit/activation on the same focused field is navigation
    // too: after a manual scroll, keyboard interaction should reveal it.
    Connections {
        target: view.focusedItem
        ignoreUnknownSignals: true
        function onTextEdited() { if (view.focusPath.length) view.resumeFocusFollowing(true); }
        function onActivated() { if (view.focusPath.length) view.resumeFocusFollowing(true); }
        function onCursorRectangleChanged() {
            if (view.followFocus && view.revealCaret && view.focusPath.length) view.scheduleReveal();
        }
    }
    onFocusedItemChanged: resumeFocusFollowing()
    onAvailableHeightChanged: scheduleReveal()
    onAvailableWidthChanged: scheduleReveal()
    onContentHeightChanged: scheduleReveal()
    onVisibleChanged: {
        if (visible) resumeFocusFollowing();
        else { if (revealTimer) revealTimer.stop(); revealPending = false; alignTallOnReveal = false; }
    }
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
