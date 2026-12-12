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
    // Keep ownership in an internal JS record, independent of synchronous
    // notifications from the public presentation properties below.
    property var _state: ({serial: 0, owner: null, dispatch: null})
    readonly property var currentSnapshot: control && control.enabled && control.visible
        ? Queue.transportSnapshot(media, transportCommand, seconds) : null
    property bool held: false
    property bool invalidated: false
    property var pressedSnapshot: null

    onCurrentSnapshotChanged: {
        if (!_state) return;
        const current = currentSnapshot;
        const dispatch = _state.dispatch;
        if (dispatch && !Queue.sameTransport(dispatch.snapshot, current))
            dispatch.invalidated = true;
        const owner = _state.owner;
        if (owner && !Queue.sameTransport(owner.snapshot, current)) {
            owner.invalidated = true;
            invalidated = true;
        }
    }
    function clearPresentation(serial) {
        held = false;
        if (_state.serial !== serial) return;
        invalidated = false;
        if (_state.serial !== serial) return;
        pressedSnapshot = null;
    }
    function reset() {
        const serial = ++_state.serial;
        _state.owner = null;
        if (_state.dispatch) _state.dispatch.invalidated = true;
        clearPresentation(serial);
    }
    function beginPress() {
        const serial = ++_state.serial;
        if (_state.dispatch) _state.dispatch.invalidated = true;
        const snapshot = currentSnapshot;
        const owner = {snapshot, invalidated: !snapshot};
        _state.owner = owner;
        pressedSnapshot = snapshot;
        if (_state.serial !== serial) return;
        invalidated = owner.invalidated;
        if (_state.serial !== serial) return;
        held = true;
    }
    function activate() {
        // A nested notification from retiring this click is not a new click.
        if (_state.dispatch) return;
        const owner = _state.owner;
        const current = currentSnapshot;
        const snapshot = owner ? owner.snapshot : current;
        const dispatch = {snapshot, invalidated: (owner && owner.invalidated)
            || !Queue.sameTransport(snapshot, current)};
        _state.dispatch = dispatch;
        _state.owner = null;
        const serial = ++_state.serial;
        try {
            clearPresentation(serial);
            // Retiring the press can synchronously change or replace it.
            // Check both the whole observation history and the live target.
            if (_state.serial === serial && !dispatch.invalidated)
                Queue.applyTransport(snapshot, currentSnapshot);
        } finally {
            _state.dispatch = null;
        }
    }
    property Connections input: Connections {
        target: guard.control
        function onPressed() { guard.beginPress(); }
        function onCanceled() { guard.reset(); }
        function onClicked() { guard.activate(); }
    }
}
