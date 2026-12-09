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
    readonly property bool presentationActive: visible && enabled && !!Window.window
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    readonly property var focusedItem: view.Window.window ? view.Window.window.activeFocusItem : null
    // Track only the focused descendant's path. Ancestor layout/transform
    // changes can move the painted target without changing its own geometry.
    // Exclude the content item: its position changes during ordinary scrolling.
    readonly property var focusPath: Geometry.focusPath(focusedItem, flickable ? flickable.contentItem : null)
    clip: true
    contentWidth: availableWidth
    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
    ScrollBar.vertical: ScrollBar {
        id: verticalBar
        policy: ScrollBar.AsNeeded
        interactive: !view.holdLocked
        onPressedChanged: if (pressed) view.suspendFocusFollowing()
    }
    // As in ToolPage, a deliberate scroll belongs to the user until focus
    // moves again. Live layout changes must not pull the viewport backwards.
    property bool followFocus: true
    function suspendFocusFollowing() {
        followFocus = false;
        revealCaret = false;
        revealPending = false;
        topPending = false;
        alignTallOnReveal = false;
    }
    property bool alignTallOnReveal: false
    property bool revealCaret: false
    function resumeFocusFollowing(editing) {
        const scroll = flickable;
        if (!presentationActive || !scroll || !focusedItem || focusedItem === scroll.contentItem) return;
        let item = focusedItem;
        while (item && item !== scroll.contentItem) item = item.parent;
        if (item !== scroll.contentItem) return;
        followFocus = true;
        revealCaret = editing === true;
        alignTallOnReveal = !revealCaret;
        if (!interactionLocked) scroll.cancelFlick();
        scheduleReveal();
    }

    // A held control owns the pointer: the view neither flicks nor moves under
    // it until every holder has let go. Pages are covered with buttons and
    // rows, so a drag that starts at once still scrolls: only a slider, or a
    // press that stays put for a moment, takes the hold.
    readonly property int interactionLocks: contactLock.count
    readonly property bool interactionLocked: interactionLocks > 0
    readonly property bool holdLocked: contactLock.locked
    property bool revealPending: false
    property bool topPending: false
    function acquireScrollLock(immediate) { return contactLock.acquire(immediate); }
    function releaseScrollLock(token) { contactLock.release(token); }
    ScrollContactLock {
        id: contactLock
        presentationActive: view.presentationActive
        dragging: !!view.flickable && view.flickable.dragging
        onLockStarted: if (view.flickable) view.flickable.cancelFlick()
    }
    Connections {
        target: view.Window.window
        function onActiveChanged() {
            if (!view.Window.window || !view.Window.window.active) {
                view.suspendFocusFollowing();
                contactLock.reset();
            }
        }
    }
    Connections {
        target: view.flickable
        function onDraggingChanged() {
            if (view.flickable.dragging) {
                view.suspendFocusFollowing();
            }
        }
        function onMovementStarted() { view.suspendFocusFollowing(); }
        function onContentXChanged() { view.scheduleReveal(); }
    }
    onInteractionLockedChanged: {
        if (interactionLocked) return;
        if (!presentationActive || !enabled) {
            topPending = false;
            revealPending = false;
            return;
        }
        if (topPending) {
            topPending = false;
            revealPending = false;
            scrollToTop();
        } else if (revealPending) {
            revealPending = false;
            scheduleReveal();
        }
    }

    function scheduleReveal() {
        if (!presentationActive || !revealTimer) return;
        if (interactionLocked) { revealPending = true; return; }
        revealTimer.restart();
    }
    Timer { id: revealTimer; interval: 0; onTriggered: view.ensureFocusVisible() }
    function scrollToTop() {
        if (!flickable) return;
        if (interactionLocked) {
            topPending = true;
            revealPending = false;
            alignTallOnReveal = false;
            revealTimer.stop();
            return;
        }
        topPending = false;
        flickable.cancelFlick();
        followFocus = true;
        revealCaret = false;
        alignTallOnReveal = false;
        revealTimer.stop();
        flickable.contentY = flickable.originY;
    }
    function ensureFocusVisible() {
        const scroll = flickable;
        if (!presentationActive || !scroll || scroll.height <= 0) return;
        if (interactionLocked) { revealPending = true; return; }
        const bounds = followFocus && !verticalBar.pressed
            ? Geometry.readingBounds(focusedItem, scroll.contentItem, scroll.contentX,
                scroll.contentX + scroll.width, scroll.height, focusPadding, revealCaret)
            : null;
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
        function onClicked() { if (view.focusPath.length) view.resumeFocusFollowing(); }
        // Cursor-only navigation (arrows, Home/End, selection) is not a
        // text edit. Follow its caret only while focus owns scrolling;
        // a programmatic move must not override a manual scroll.
        function onCursorPositionChanged() {
            if (!view.presentationActive || !view.followFocus || !view.focusPath.length) return;
            view.revealCaret = true;
            view.alignTallOnReveal = false;
            view.scheduleReveal();
        }
        function onCursorRectangleChanged() {
            if (view.followFocus && view.revealCaret && view.focusPath.length) view.scheduleReveal();
        }
    }
    onFocusedItemChanged: resumeFocusFollowing()
    onAvailableHeightChanged: scheduleReveal()
    onAvailableWidthChanged: scheduleReveal()
    onContentHeightChanged: scheduleReveal()
    onPresentationActiveChanged: {
        if (presentationActive) { resumeFocusFollowing(); scheduleReveal(); }
        else {
            if (revealTimer) revealTimer.stop();
            revealPending = false;
            topPending = false;
            alignTallOnReveal = false;
            revealCaret = false;
        }
    }
    onContentItemChanged: {
        if (contactLock) {
            suspendFocusFollowing();
            contactLock.reset();
        }
        resumeFocusFollowing();
    }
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
