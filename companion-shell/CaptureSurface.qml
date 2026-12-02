// SPDX-License-Identifier: MIT
import QtQml

// One participant per output. Report actual surface/focus state so capture is
// independent of animation recipes, display count, and the order they settle.
QtObject {
    id: surface
    property var captureState: null
    property bool panelVisible: false
    property bool dockVisible: false
    property bool islandExpanded: false
    property bool islandResizing: false
    property bool focusHeld: false
    property bool focusReturning: false
    readonly property bool readyForCapture: !panelVisible && !dockVisible
        && !islandExpanded && !islandResizing && !focusHeld && !focusReturning

    property bool mounted: false
    property var registeredState: null

    function updateRegistration() {
        if (!mounted || registeredState === captureState) return;
        if (registeredState) registeredState.unregisterSurface(surface);
        registeredState = captureState;
        if (registeredState) registeredState.registerSurface(surface);
    }

    onCaptureStateChanged: updateRegistration()
    onReadyForCaptureChanged: if (registeredState) registeredState.refreshSurfaces()
    Component.onCompleted: {
        mounted = true;
        updateRegistration();
    }
    Component.onDestruction: {
        mounted = false;
        if (registeredState) registeredState.unregisterSurface(surface);
    }
}
