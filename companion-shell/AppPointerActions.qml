// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick

// Own secondary mouse presses through release. A passive tap observer can
// cancel a drag yet leave the button a primary click. Keep left clicks,
// touch taps and touch holds with the button itself.
MouseArea {
    required property var entry
    property var pageToken: null
    property var intent: null
    readonly property bool ownerFocused: !!parent && parent.activeFocus
    signal triggered(var selected, int button)

    anchors.fill: parent
    acceptedButtons: Qt.RightButton | Qt.MiddleButton
    onPressed: mouse => {
        intent = entry && mouse.buttons === mouse.button
            ? {id: entry.id, button: mouse.button, x: mouse.x, y: mouse.y} : null;
    }
    onPositionChanged: mouse => {
        if (intent && Math.abs(mouse.x - intent.x) + Math.abs(mouse.y - intent.y)
                > Qt.styleHints.startDragDistance) intent = null;
    }
    // A search refresh, same-ID replacement or page change invalidates the
    // original press even if the delegate is visible again on release.
    onEntryChanged: intent = null
    onPageTokenChanged: intent = null
    onOwnerFocusedChanged: if (!ownerFocused) intent = null
    onVisibleChanged: if (!visible) intent = null
    onEnabledChanged: if (!enabled) intent = null
    onCanceled: intent = null
    onExited: intent = null
    onClicked: mouse => {
        const held = intent;
        intent = null;
        if (enabled && visible && held && entry && held.id === entry.id && held.button === mouse.button)
            triggered(entry, mouse.button);
    }
}
