// SPDX-License-Identifier: MIT
import QtQml

// Registers the polkit authentication agent only in the standalone session.
// Plasma sessions run polkit-kde-agent, and two agents must never compete.
//
// The agent is created at run time, so a Quickshell built without
// Quickshell.Services.Polkit only logs one warning and the shell still starts.
QtObject {
    id: gate
    property bool standaloneMode: false
    property var theme: null
    property string outputName: ""
    // Tests substitute a stand-in host; production loads PolkitAgentHost.qml.
    property Component hostComponent: null
    property url source: Qt.resolvedUrl("PolkitAgentHost.qml")
    property var host: null
    // Why the agent could not be created, for diagnostics only.
    property string unavailableReason: ""

    function sync() {
        if (!standaloneMode) {
            if (host) host.destroy();
            host = null;
            return;
        }
        if (host || unavailableReason) return;
        const component = hostComponent || Qt.createComponent(source);
        if (component.status !== Component.Ready) {
            unavailableReason = component.errorString() || "component not ready";
            console.warn("Marshmallow: polkit authentication agent unavailable: " + unavailableReason.trim());
            return;
        }
        const created = component.createObject(gate, {theme: gate.theme, outputName: gate.outputName});
        if (!created) {
            unavailableReason = "could not create the agent";
            console.warn("Marshmallow: polkit authentication agent unavailable: " + unavailableReason);
            return;
        }
        host = created;
    }
    onStandaloneModeChanged: sync()
    onThemeChanged: if (host) host.theme = theme
    onOutputNameChanged: if (host) host.outputName = outputName
    Component.onCompleted: sync()
}
