// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQml.Models
import "design.js" as Design
import "FocusGeometry.js" as Geometry

// A form stays reachable with a keyboard even on a short, rotated display.
Item {
    id: page
    default property alias contentData: contents.data
    readonly property alias scroller: scroll
    property bool followFocus: true
    property bool alignTallOnReveal: false
    property bool revealCaret: false
    // Same contact-owner contract as FocusScrollView, used by the shared
    // PointerPull on every TouchButton. A quick drag is still a scroll;
    // a deliberate hold keeps the input plane and focus reveal stationary.
    property int interactionLocks: 0
    readonly property bool interactionLocked: interactionLocks > 0
    property bool holdLocked: false
    property bool revealPending: false
    function acquireScrollLock(immediate) {
        interactionLocks = Math.max(0, interactionLocks) + 1;
        if (holdLocked) return;
        if (immediate === true) lockHold();
        else if (!holdDelay.running && !scroll.dragging) holdDelay.restart();
    }
    function lockHold() {
        holdDelay.stop();
        if (!interactionLocked) return;
        holdLocked = true;
        scroll.cancelFlick();
    }
    function releaseScrollLock() {
        interactionLocks = Math.max(0, interactionLocks - 1);
        if (interactionLocked) return;
        holdDelay.stop();
        holdLocked = false;
        if (revealPending) {
            revealPending = false;
            revealAfterLayout();
        }
    }
    function suspendFollowingFocus() {
        holdDelay.stop();
        followFocus = false;
        alignTallOnReveal = false;
        revealCaret = false;
        revealPending = false;
    }
    readonly property var focusPath: Geometry.focusPath(
        page.Window.window ? page.Window.window.activeFocusItem : null, scroll.contentItem)
    onFocusPathChanged: revealAfterLayout()
    implicitHeight: Math.min(600, contents.implicitHeight)
    function focusedDescendant() {
        const window = page.Window.window;
        const item = window ? window.activeFocusItem : null;
        if (!item || !item.visible) return null;
        let ancestor = item;
        while (ancestor && ancestor !== contents) ancestor = ancestor.parent;
        return ancestor ? item : null;
    }
    function revealFocusedItem() {
        if (!page.visible || scroll.height <= 0) return;
        if (interactionLocked) { revealPending = true; return; }
        const item = focusedDescendant();
        const itemBounds = followFocus ? Geometry.visibleBounds(item, scroll.contentItem) : null;
        // Prefer the whole field when it fits. Revealing only its caret can
        // leave the field's padding and outline clipped after manual scrolling.
        const bounds = revealCaret && itemBounds && itemBounds.bottom - itemBounds.top > scroll.height - 12
            ? Geometry.editBounds(item, scroll.contentItem) : itemBounds;
        const next = Geometry.reveal(scroll.contentY, scroll.originY, scroll.contentHeight,
            scroll.height, bounds ? bounds.top : NaN, bounds ? bounds.bottom : NaN, 6, alignTallOnReveal);
        alignTallOnReveal = false;
        if (Math.abs(scroll.contentY - next) > 0.5) {
            scroll.cancelFlick();
            scroll.contentY = next;
        }
    }
    function revealAfterLayout() {
        // Result visibility and wrapped labels can change geometry after focus
        // moves. Coalesce updates in an owned timer so closing the page also
        // cancels pending work instead of calling into a destroyed QML context.
        if (!page.visible || !focusUpdate) return;
        if (interactionLocked) { revealPending = true; return; }
        focusUpdate.restart();
    }
    onVisibleChanged: {
        if (!focusUpdate) return;
        if (!visible) {
            focusUpdate.stop();
            holdDelay.stop();
            revealPending = false;
            alignTallOnReveal = false;
        }
        else if (focusedDescendant()) resumeFollowingFocus();
        else revealAfterLayout();
    }
    function resumeFollowingFocus(editing) {
        if (!page.visible) return;
        if (!focusedDescendant()) return;
        // A new focus or an edit is explicit navigation, including while a
        // touch flick is settling. A resize alone does not restore stale focus.
        followFocus = true;
        revealCaret = editing === true;
        alignTallOnReveal = !revealCaret;
        if (!interactionLocked) scroll.cancelFlick();
        revealFocusedItem();
        revealAfterLayout();
    }
    data: [
        Timer {
            id: holdDelay
            interval: 160
            onTriggered: if (page.visible && page.interactionLocked && !scroll.dragging) page.lockHold()
        },
        Timer {
            id: focusUpdate
            interval: 0
            repeat: false
            onTriggered: page.revealFocusedItem()
        },
        Flickable {
            id: scroll
            anchors.fill: parent
            contentWidth: width
            contentHeight: contents.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            flickableDirection: Flickable.VerticalFlick
            interactive: !page.holdLocked
            // Direct contentY updates used above do not start movement. Touch
            // drags, kinetic scrolling and wheel input do, so preserve the view
            // the user chose until they navigate or edit a control again.
            onMovementStarted: page.suspendFollowingFocus()
            onDraggingChanged: if (dragging) page.suspendFollowingFocus()
            onContentHeightChanged: page.revealAfterLayout()
            onHeightChanged: page.revealAfterLayout()
            onWidthChanged: page.revealAfterLayout()
            ScrollIndicator.vertical: ScrollIndicator {}
            ColumnLayout {
                id: contents
                width: scroll.width
                spacing: Design.spacing[2]
            }
        },
        Instantiator {
            model: page.focusPath
            delegate: Connections {
                required property var modelData
                target: modelData
                function onHeightChanged() { page.revealAfterLayout(); }
                function onWidthChanged() { page.revealAfterLayout(); }
                function onYChanged() { page.revealAfterLayout(); }
                function onXChanged() { page.revealAfterLayout(); }
                function onScaleChanged() { page.revealAfterLayout(); }
                function onRotationChanged() { page.revealAfterLayout(); }
                function onTransformOriginChanged() { page.revealAfterLayout(); }
                function onClipChanged() { page.revealAfterLayout(); }
                function onVisibleChanged() { page.revealAfterLayout(); }
            }
        },
        Connections {
            target: page.Window.window
            function onActiveFocusItemChanged() {
                page.resumeFollowingFocus();
            }
        },
        Connections {
            target: page.Window.window ? page.Window.window.activeFocusItem : null
            ignoreUnknownSignals: true
            // A focused field can remain focused after the user scrolls away.
            // Listen to user edits/actions, not programmatic text changes.
            function onPressed() { page.resumeFollowingFocus(); }
            function onTextEdited() { page.resumeFollowingFocus(true); }
            function onActivated() { page.resumeFollowingFocus(true); }
            function onCursorRectangleChanged() {
                if (page.followFocus && page.revealCaret && page.focusedDescendant()) page.revealAfterLayout();
            }
            function onClicked() { page.resumeFollowingFocus(); }
        }
    ]
}
