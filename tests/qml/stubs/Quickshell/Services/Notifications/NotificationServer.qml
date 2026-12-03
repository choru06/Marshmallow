import QtQml

// Stand-in for Quickshell's notification service. Tests deliver notes through
// `notification`, as the real server does for a new id; a replacement keeps
// the same object and only changes its properties, as in Quickshell 0.3.2.
QtObject {
    property bool keepOnReload: true
    property bool bodySupported: false
    property bool actionsSupported: false
    property bool imageSupported: false
    property bool persistenceSupported: false
    signal notification(var notification)
    readonly property QtObject trackedNotifications: QtObject { property var values: [] }
    function track(note) {
        if (!trackedNotifications.values.includes(note))
            trackedNotifications.values = trackedNotifications.values.concat([note]);
    }
    function untrack(note) {
        trackedNotifications.values = trackedNotifications.values.filter(item => item !== note);
    }
}
