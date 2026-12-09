// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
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
        const item = focusedDescendant();
        const bounds = followFocus ? (revealCaret ? Geometry.editBounds(item, scroll.contentItem)
            : Geometry.visibleBounds(item, scroll.contentItem)) : null;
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
        if (page.visible && focusUpdate) focusUpdate.restart();
    }
    onVisibleChanged: {
        if (!focusUpdate) return;
        if (!visible) focusUpdate.stop();
        else revealAfterLayout();
    }
    function resumeFollowingFocus(editing) {
        if (!page.visible) return;
        if (!focusedDescendant()) return;
        // A new focus or an edit is explicit navigation, including while a
        // touch flick is settling. A resize alone does not restore stale focus.
        scroll.cancelFlick();
        followFocus = true;
        revealCaret = editing === true;
        alignTallOnReveal = !revealCaret;
        revealFocusedItem();
        revealAfterLayout();
    }
    data: [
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
            // Direct contentY updates used above do not start movement. Touch
            // drags, kinetic scrolling and wheel input do, so preserve the view
            // the user chose until they navigate or edit a control again.
            onMovementStarted: { page.followFocus = false; page.alignTallOnReveal = false; page.revealCaret = false; }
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
