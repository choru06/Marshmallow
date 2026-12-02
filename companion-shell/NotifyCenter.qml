import QtQuick
import Quickshell
import Quickshell.Services.Notifications
import "NotificationPolicy.js" as Policy

// The shell's own notification service. It only receives anything while no other
// service holds org.freedesktop.Notifications, and takes over when that one leaves.
Scope {
    id: center
    // Do not disturb: keep notifications in the list but show no popup, except critical ones.
    property bool quiet: false
    readonly property var tracked: server.trackedNotifications.values.slice()
    readonly property var list: tracked.filter(note => !note.transient).reverse()
    readonly property int count: list.length
    readonly property int historyLimit: 100
    property var popups: []
    // When each notification arrived, by its ID.
    property var arrived: ({})
    onTrackedChanged: Qt.callLater(pruneHistory)
    function pruneHistory() {
        const live = server.trackedNotifications.values.slice();
        popups = popups.filter(note => live.includes(note));
        for (const note of Policy.expiredHistory(live, popups, historyLimit, NotificationUrgency.Critical))
            note.expire();
        arrived = Policy.retainedTimes(server.trackedNotifications.values, arrived);
    }
    function age(note, now) {
        const since = arrived[note.id];
        if (!since) return "";
        const minutes = Math.floor((now.getTime() - since) / 60000);
        if (minutes < 1) return "방금";
        if (minutes < 60) return minutes + "분 전";
        if (minutes < 24 * 60) return Math.floor(minutes / 60) + "시간 전";
        return Math.floor(minutes / (24 * 60)) + "일 전";
    }

    function forgetPopup(note) {
        if (popups.indexOf(note) >= 0) popups = popups.filter(item => item !== note);
        Qt.callLater(pruneHistory);
    }
    function dismissPopup(note) {
        forgetPopup(note);
        if (note && note.tracked && server.trackedNotifications.values.includes(note) && note.transient) note.expire();
    }
    function clearAll() {
        popups = [];
        for (const note of server.trackedNotifications.values.slice()) note.dismiss();
    }
    function clean(text) {
        return String(text || "").replace(/<br\s*\/?>/gi, "\n").replace(/<[^>]*>/g, "")
            .replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, "\"").replace(/&apos;/g, "'").replace(/&amp;/g, "&");
    }
    function iconFor(note) {
        for (const value of [note.image, note.appIcon, note.desktopEntry]) {
            const local = Policy.safeImageSource(value);
            if (local) return local;
            if (Policy.isIconName(value)) {
                const icon = Quickshell.iconPath(value, true);
                if (icon) return icon;
            }
        }
        return "";
    }

    NotificationServer {
        id: server
        keepOnReload: false
        bodySupported: true
        actionsSupported: true
        imageSupported: true
        persistenceSupported: true
        onNotification: note => {
            note.tracked = true;
            const times = Object.assign({}, center.arrived);
            times[note.id] = Date.now();
            center.arrived = times;
            if (!center.quiet || note.urgency === NotificationUrgency.Critical) {
                const previous = center.popups;
                center.popups = [note].concat(center.popups.filter(item => item !== note)).slice(0, 4);
                for (const old of previous) {
                    if (!center.popups.includes(old) && server.trackedNotifications.values.includes(old) && old.transient)
                        old.expire();
                }
            } else if (note.transient) {
                note.expire();
            }
            Qt.callLater(center.pruneHistory);
        }
    }
}
