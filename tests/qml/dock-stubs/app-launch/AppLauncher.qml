import QtQml

QtObject {
    property var sharedLauncher: null
    property var visibleAppIds: []
    property bool dark: false
    // Mirrors the real launcher: saved lab profiles report failures here.
    signal launchFailed(string appId, string appName, string message)
    signal launchOutcomeUnknown(string appId, string appName)
    signal profileLaunchAccepted(string appId)
    property var dispatchedIds: []
    function hasRecentDispatch(id) { return dispatchedIds.includes(id); }
    property var pendingProfiles: []
    property var awaitingProfiles: []
    function profileWindowWaitRemaining(appId) { return awaitingProfiles.includes(String(appId)) ? 1000 : 0; }
    function hasPendingProfile(appId) { return pendingProfiles.includes(String(appId)) || profileWindowWaitRemaining(appId) > 0; }
    property int launches: 0
    function launch(entry, enabled, flavour) { launches += 1; }
}
