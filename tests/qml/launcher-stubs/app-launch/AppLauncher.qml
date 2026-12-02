import QtQml

QtObject {
    property bool dark: false
    // Mirrors the real launcher: saved lab profiles report failures here.
    signal launchFailed(string message)
    property int launches: 0
    function launch(entry, enabled, flavour) { launches += 1; }
}
