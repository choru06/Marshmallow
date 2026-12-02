import QtQml
import Quickshell

QtObject {
    property bool dark: false
    // Mirrors the real launcher: saved lab profiles report failures here.
    signal launchFailed(string message)
    function launch(entry, enabled, flavour) { Quickshell.testLastLaunch = entry.id; }
}
