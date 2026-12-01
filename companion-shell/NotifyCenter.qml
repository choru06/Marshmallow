import QtQuick
import Quickshell
import Quickshell.Services.Notifications

// The shell's own notification service. It only receives anything while no other
// service holds org.freedesktop.Notifications, and takes over when that one leaves.
Scope {
    id: center
    // Do not disturb: keep notifications in the list but show no popup, except critical ones.
    property bool quiet: false
    readonly property var list: server.trackedNotifications.values.slice().reverse()
    readonly property int count: list.length
    property var popups: []
    // When each notification arrived, by its ID.
    property var arrived: ({})
    function age(note, now) {
        const since = arrived[note.id];
        if (!since) return "";
        const minutes = Math.floor((now.getTime() - since) / 60000);
        if (minutes < 1) return "방금";
        if (minutes < 60) return minutes + "분 전";
        if (minutes < 24 * 60) return Math.floor(minutes / 60) + "시간 전";
        return Math.floor(minutes / (24 * 60)) + "일 전";
    }

    function dismissPopup(note) {
        if (popups.indexOf(note) >= 0) popups = popups.filter(item => item !== note);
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
        if (note.image) return note.image;
        const name = note.appIcon || "";
        if (name.startsWith("/")) return "file://" + name;
        if (name.startsWith("file:")) return name;
        return name ? Quickshell.iconPath(name, true) : "";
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
            if (!center.quiet || note.urgency === NotificationUrgency.Critical)
                center.popups = [note].concat(center.popups.filter(item => item !== note)).slice(0, 4);
        }
    }
}
