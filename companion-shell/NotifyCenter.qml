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
    // Newest first. An entry its app updated in place moves up with its new time.
    readonly property var list: {
        const notes = tracked.filter(note => !note.transient).reverse();
        const times = arrived;
        const order = notes.map((note, index) => ({note: note, index: index, at: times[note.id] || 0}));
        order.sort((a, b) => (b.at - a.at) || (a.index - b.index));
        return order.map(item => item.note);
    }
    readonly property int count: list.length
    readonly property int historyLimit: 100
    property var popups: []
    // When each notification arrived, by its ID.
    property var arrived: ({})
    onQuietChanged: if (quiet) suppressOrdinaryPopups()
    onTrackedChanged: Qt.callLater(pruneHistory)
    function suppressOrdinaryPopups() {
        const hidden = popups.filter(note => note.urgency !== NotificationUrgency.Critical);
        // Remove cards first: expiry can synchronously change trackedNotifications.
        popups = popups.filter(note => note.urgency === NotificationUrgency.Critical);
        for (const note of hidden)
            if (note.transient && note.tracked && server.trackedNotifications.values.includes(note)) note.expire();
        Qt.callLater(pruneHistory);
    }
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

    // A new notification, or one whose app replaced its text: it becomes the
    // newest entry and pops up again unless do-not-disturb holds it back.
    function present(note) {
        const times = Object.assign({}, arrived);
        times[note.id] = Date.now();
        arrived = times;
        if (!quiet || note.urgency === NotificationUrgency.Critical) {
            // A card already on screen keeps its place and reading time; its text follows the note.
            if (popups.indexOf(note) < 0) {
                const previous = popups;
                popups = [note].concat(popups).slice(0, 4);
                for (const old of previous) {
                    if (!popups.includes(old) && server.trackedNotifications.values.includes(old) && old.transient)
                        old.expire();
                }
            }
        } else if (note.transient) {
            note.expire();
        }
        Qt.callLater(pruneHistory);
    }
    function noteUpdated(note) {
        if (!note || !note.tracked || !server.trackedNotifications.values.includes(note)) return;
        present(note);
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
    function clean(text) { return Policy.cleanText(text); }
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
        objectName: "notificationServer"
        keepOnReload: false
        bodySupported: true
        actionsSupported: true
        imageSupported: true
        persistenceSupported: true
        onNotification: note => {
            note.tracked = true;
            // An app that updates its notification in place (replaces_id) gets no
            // new signal from the server: the same object only changes its text.
            note.summaryChanged.connect(() => center.noteUpdated(note));
            note.bodyChanged.connect(() => center.noteUpdated(note));
            center.present(note);
        }
    }
}
