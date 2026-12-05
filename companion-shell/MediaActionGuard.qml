// SPDX-License-Identifier: MIT
import QtQml
import "MediaQueueLogic.js" as Queue

// Attach to an existing button without changing its visuals or input geometry.
QtObject {
    id: guard
    objectName: "mediaActionGuard"
    required property var control
    required property var media
    required property string transportCommand
    property real seconds: 0
    readonly property var currentSnapshot: control && control.enabled && control.visible
        ? Queue.transportSnapshot(media, transportCommand, seconds) : null
    property bool held: false
    property bool invalidated: false
    property var pressedSnapshot: null

    onCurrentSnapshotChanged: {
        if (held && !Queue.sameTransport(pressedSnapshot, currentSnapshot))
            invalidated = true;
    }
    function reset() {
        held = false;
        invalidated = false;
        pressedSnapshot = null;
    }
    property Connections input: Connections {
        target: guard.control
        function onPressed() {
            guard.pressedSnapshot = guard.currentSnapshot;
            guard.invalidated = !guard.pressedSnapshot;
            guard.held = true;
        }
        function onCanceled() { guard.reset(); }
        function onClicked() {
            // Keyboard/accessibility click() can arrive without pressed().
            const current = guard.currentSnapshot;
            const expected = guard.held ? guard.pressedSnapshot : current;
            const valid = !guard.invalidated;
            guard.reset();
            if (valid) Queue.applyTransport(expected, current);
        }
    }
}
