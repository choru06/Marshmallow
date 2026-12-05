import QtQml

QtObject {
    property bool dark: false
    // Mirrors the real launcher: saved lab profiles report failures here.
    signal launchFailed(string appId, string appName, string message)
    signal launchOutcomeUnknown(string appId, string appName)
    signal profileLaunchAccepted(string appId)
    property var pendingProfiles: []
    function hasPendingProfile(appId) { return pendingProfiles.includes(String(appId)); }
    property int launches: 0
    function launch(entry, enabled, flavour) { launches += 1; }
}
