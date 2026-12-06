// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Wayland
import Quickshell.Services.Polkit
import "PolkitLogic.js" as Logic

// The standalone session's polkit authentication agent. Only
// PolkitAgentGate creates this, and only in standalone mode: under Plasma,
// polkit-kde-agent owns the session's agent registration.
//
// When polkit is missing or another agent is already registered for the
// session, Quickshell leaves isRegistered false and no request ever arrives,
// so nothing is shown. The dialog is a full-screen overlay layer on the output
// in use, with exclusive keyboard focus only while a request is live.
Scope {
    id: host
    required property var theme
    // ScreenShell's output in use; the dialog stays where it opened.
    property string outputName: ""
    readonly property bool registered: agent.isRegistered
    readonly property var flow: agent.flow
    readonly property bool shown: Logic.dialogShown(agent.isRegistered, agent.flow)
    property var targetScreen: null

    function placeDialog() {
        host.targetScreen = Logic.screenFor(Quickshell.screens, host.outputName);
    }
    onShownChanged: if (shown) placeDialog()

    PolkitAgent { id: agent }

    // One diagnostic line, never a dialog, when the agent stays unregistered.
    Timer {
        interval: 5000
        running: true
        onTriggered: if (!agent.isRegistered)
            console.info("Marshmallow: polkit authentication agent not registered (polkit unavailable or another agent is active).");
    }

    PanelWindow {
        id: window
        screen: host.targetScreen
        visible: (host.shown || prompt.settling) && host.targetScreen !== null
        anchors { left: true; right: true; top: true; bottom: true }
        color: "transparent"
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.namespace: "polkit"
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.keyboardFocus: host.shown ? WlrKeyboardFocus.Exclusive : WlrKeyboardFocus.None

        PolkitPrompt {
            id: prompt
            anchors.fill: parent
            focus: true
            theme: host.theme
            flow: host.flow
            shown: host.shown
        }
    }
}
