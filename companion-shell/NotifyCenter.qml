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
    // Independent of the saved manual/focus setting: expiring a temporary
    // period must never turn off a manual or focus-owned quiet mode.
    property double temporaryQuietUntil: 0
    property int temporaryQuietDuration: 60
    property int temporaryQuietRemaining: 0
    readonly property bool effectiveQuiet: quiet || temporaryQuietRemaining > 0
    function refreshTemporaryQuiet(at) {
        if (!temporaryQuietUntil) return;
        const minutes = Policy.temporaryQuietMinutes(temporaryQuietUntil,
            at === undefined ? Date.now() : at, temporaryQuietDuration);
        temporaryQuietRemaining = minutes;
        if (!minutes) temporaryQuietUntil = 0;
    }
    function startTemporaryQuiet(minutes) {
        // Preserve the original no-argument one-hour action.
        const duration = minutes === undefined ? 60 : minutes;
        if (!Policy.temporaryQuietDurations.includes(duration)) return false;
        const now = Date.now();
        refreshTemporaryQuiet(now);
        if (quiet || temporaryQuietUntil) return false;
        temporaryQuietDuration = duration;
        temporaryQuietUntil = now + duration * 60000;
        refreshTemporaryQuiet(now);
        return true;
    }
    function stopTemporaryQuiet() {
        if (!temporaryQuietUntil) return false;
        temporaryQuietUntil = 0;
        temporaryQuietRemaining = 0;
        return true;
    }
    // Compare the absolute deadline after suspend or delayed frames. No
    // wakeups while off; a delivery also checks expiry before choosing a popup.
    Timer {
        interval: 1000
        repeat: true
        running: center.temporaryQuietUntil > 0
        onTriggered: center.refreshTemporaryQuiet()
    }
    // Explicit display-name groups whose ordinary popups stay in history only.
    // With shell settings (Config) they survive a restart; they are written
    // only by an explicit choice, never at start. Without settings (tests, an
    // embedding without Config) the choice lasts for this session. Never
    // modify app settings: a display name is not an authenticated app ID.
    property var settings: null
    property var mutedApps: []
    readonly property var storedMutedApps: settings && settings.settingsLoaded === true
        && settings.editingOptions && Array.isArray(settings.editingOptions.notificationMutedApps)
        ? settings.editingOptions.notificationMutedApps : null
    // Adopt a changed saved list, including a rollback after a failed write.
    function adoptStoredMutedApps() {
        const stored = storedMutedApps;
        if (stored !== null && !Policy.sameMutedApps(stored, mutedApps)) mutedApps = stored.slice();
    }
    onStoredMutedAppsChanged: adoptStoredMutedApps()
    Component.onCompleted: adoptStoredMutedApps()
    function setAppMuted(app, muted) {
        const key = Policy.muteKey(app);
        if (!key || (muted && !list.some(note=>Policy.muteKey(note.appName) === key))) return false;
        const next = Policy.changeMutedApps(mutedApps,key,muted);
        if (next === mutedApps) return false;
        if (settings) {
            // The saved list is the single owner; a refused write changes nothing.
            if (storedMutedApps === null || typeof settings.setOption !== "function"
                    || settings.setOption("notificationMutedApps", next) !== true) return false;
            adoptStoredMutedApps();
            return true;
        }
        mutedApps = next;
        return true;
    }
    onMutedAppsChanged: suppressOrdinaryPopups()
    // History retention ("알림 보관 기간"): 0 keeps entries for the session,
    // as before. History lives in memory only and is never written to disk.
    readonly property var storedOptions: settings && settings.settingsLoaded === true
        && settings.editingOptions && typeof settings.editingOptions === "object" ? settings.editingOptions : null
    readonly property int retentionMinutes: storedOptions
        ? Policy.retentionMinutes(storedOptions.notificationRetentionMinutes) : 0
    onRetentionMinutesChanged: Qt.callLater(pruneHistory)
    // Lock-screen privacy ("잠금 중 알림 내용 숨기기", on unless turned off).
    // shell.qml reports the session lock; cards then show only the app name.
    property bool locked: false
    readonly property bool hideContentWhileLocked: !(storedOptions && storedOptions.notificationLockPrivacy === false)
    readonly property bool contentHidden: locked && hideContentWhileLocked
    // The history page asks for a check when it opens; arrivals and removals
    // already prune. Returns how many entries aged out.
    function checkRetention(at) {
        if (updateBatch.pending.size !== 0 || updateBatch.flushing || updateBatch.expiring) {
            Qt.callLater(pruneHistory);
            return 0;
        }
        return applyRetention(at === undefined ? Date.now() : at);
    }
    function applyRetention(now) {
        const expired = Policy.retentionExpired(server.trackedNotifications.values.slice(), arrived, popups,
            retentionMinutes, NotificationUrgency.Critical, now);
        for (const note of expired) if (note.tracked !== false) note.expire();
        const delay = Policy.nextRetentionDelay(server.trackedNotifications.values, arrived, popups,
            retentionMinutes, NotificationUrgency.Critical, now);
        const interval = Policy.retentionCheckInterval(delay);
        if (interval < 0) retentionCheck.stop();
        else {
            retentionCheck.interval = interval;
            retentionCheck.restart();
        }
        return expired.length;
    }
    // One single-shot wakeup at the next deadline (bounded to 1 min–1 h);
    // stopped whenever nothing can age out, so session retention never wakes.
    Timer {
        id: retentionCheck
        objectName: "notificationRetentionCheck"
        repeat: false
        onTriggered: center.checkRetention()
    }
    readonly property var tracked: server.trackedNotifications.values.slice()
    // Newest presentation first, including in-place updates.
    readonly property var list: Policy.historyNewestFirst(tracked, arrivalOrder)
    readonly property int count: list.length
    // Session-memory acknowledgements; never dismiss or persist a notification.
    property var readOrder: ({})
    readonly property int unreadCount: Policy.unreadCount(list, arrivalOrder, readOrder)
    function markRead(targets) {
        const next = Policy.markRead(list, arrivalOrder, readOrder, targets);
        if (next === readOrder) return false;
        readOrder = next;
        return true;
    }
    function markUnread(targets) {
        const next = Policy.markUnread(list, arrivalOrder, readOrder, targets);
        if (next === readOrder) return false;
        readOrder = next;
        return true;
    }
    readonly property int historyLimit: 100
    property var popups: []
    // When each notification arrived, by its ID.
    property var arrived: ({})
    // Separate the display age from the ordering/confirmation revision.
    property var arrivalOrder: ({})
    property double nextArrival: 0
    onEffectiveQuietChanged: if (effectiveQuiet) suppressOrdinaryPopups()
    onTrackedChanged: Qt.callLater(pruneHistory)
    function suppressOrdinaryPopups() {
        const plan=Policy.suppressedPopups(popups,NotificationUrgency.Critical,effectiveQuiet,mutedApps);
        // Remove cards first: expiry can synchronously change trackedNotifications.
        popups=plan.retained;
        queuePopupExpirations(plan.expire);
        Qt.callLater(pruneHistory);
    }
    function pruneHistory() {
        // A tracked model change may queue pruning before onNotification's
        // delivery batch. Its new rows do not have arrival revisions yet.
        // Let the complete batch commit before deciding which note is oldest.
        if (updateBatch.pending.size !== 0 || updateBatch.flushing || updateBatch.expiring) {
            Qt.callLater(pruneHistory);
            return;
        }
        const live = server.trackedNotifications.values.slice();
        const retainedPopups = popups.filter(note => live.includes(note));
        if (retainedPopups.length !== popups.length) popups = retainedPopups;
        for (const note of Policy.expiredHistory(live, popups, historyLimit, NotificationUrgency.Critical, arrivalOrder))
            note.expire();
        applyRetention(Date.now());
        // Expiry can synchronously change trackedNotifications; read again.
        const nextArrived = Policy.retainedTimes(server.trackedNotifications.values, arrived);
        if (nextArrived !== arrived) arrived = nextArrived;
        const nextOrder = Policy.retainedTimes(server.trackedNotifications.values, arrivalOrder);
        if (nextOrder !== arrivalOrder) arrivalOrder = nextOrder;
        const nextRead = Policy.retainedTimes(list, readOrder);
        if (nextRead !== readOrder) readOrder = nextRead;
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
        refreshTemporaryQuiet();
        const order = Object.assign({}, arrivalOrder);
        order[note.id] = ++nextArrival;
        arrivalOrder = order;
        const times = Object.assign({}, arrived);
        times[note.id] = Date.now();
        arrived = times;
        const plan = Policy.popupPlan(popups, note, 4, NotificationUrgency.Critical, effectiveQuiet, mutedApps);
        // Keep existing delegates and reading time when the order is unchanged.
        if (plan.retained.length !== popups.length || plan.retained.some((item, index) => item !== popups[index]))
            popups = plan.retained;
        queuePopupExpirations(plan.expire);
        Qt.callLater(pruneHistory);
    }
    // Notify(replaces_id) changes multiple properties on the same QObject.
    // Defer all popup/expiry decisions until its final observed properties
    // are available. One batch has at most one delivery per live object.
    readonly property var updateBatch: ({pending:new Set(),flushing:false,expiry:new Set(),expiring:false})
    // Policy can provisionally evict a transient card before a later
    // replacement in the same delivery batch restores it. Closing the
    // QObject here would destroy the replacement before it is presented.
    function queuePopupExpirations(notes) {
        for (const note of notes) updateBatch.expiry.add(note);
        flushPopupExpirations();
    }
    function flushPopupExpirations() {
        if (updateBatch.flushing || updateBatch.expiring || updateBatch.pending.size) return;
        const candidates = updateBatch.expiry;
        updateBatch.expiry = new Set();
        updateBatch.expiring = true;
        try {
            for (const note of candidates) {
                // Closing a note can synchronously enqueue a new delivery.
                // Do not decide any subsequent lifetime until that batch settles.
                if (updateBatch.pending.size) {
                    updateBatch.expiry.add(note);
                    continue;
                }
                if (note && note.tracked && note.transient && !popups.includes(note)
                        && server.trackedNotifications.values.includes(note)) note.expire();
            }
        } finally {
            updateBatch.expiring = false;
            if (updateBatch.expiry.size && !updateBatch.pending.size)
                Qt.callLater(center.flushPopupExpirations);
        }
    }
    function noteUpdated(note) {
        if (!note || !note.tracked || !server.trackedNotifications.values.includes(note)) return;
        enqueueNote(note);
    }
    function enqueueNote(note) {
        // New arrivals are inserted into Quickshell's model only after
        // onNotification returns. Validate their membership at flush.
        // Keep the last observed order of both new and replacement notes.
        updateBatch.pending.delete(note);
        updateBatch.pending.add(note);
        Qt.callLater(center.flushNoteUpdates);
    }
    function flushNoteUpdates() {
        if (updateBatch.flushing || updateBatch.expiring) {
            Qt.callLater(center.flushNoteUpdates);
            return;
        }
        const pending = updateBatch.pending;
        updateBatch.pending = new Set();
        updateBatch.flushing = true;
        try {
            for (const note of pending) {
                if (note && note.tracked && server.trackedNotifications.values.includes(note))
                    present(note);
            }
        } finally {
            updateBatch.flushing = false;
            flushPopupExpirations();
        }
    }
    function watchActionLabels(note, observed) {
        const current = new Set(Array.from(note.actions || []));
        for (const [action, changed] of observed) {
            if (!current.has(action)) {
                if (action && action.textChanged) action.textChanged.disconnect(changed);
                observed.delete(action);
            }
        }
        for (const action of current) {
            if (!action || !action.textChanged || observed.has(action)) continue;
            const changed = () => {
                if (observed.has(action)) center.noteUpdated(note);
            };
            observed.set(action, changed);
            action.textChanged.connect(changed);
        }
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
    // withoutImage: only the app's own icon, never the sender's picture.
    function iconFor(note, withoutImage) {
        for (const value of Policy.presentedImageCandidates(note, withoutImage === true)) {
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
            // A replacement can change urgency, app, actions, or lifetime
            // without new summary/body text. Observe all displayed fields.
            const changed = () => center.noteUpdated(note);
            note.summaryChanged.connect(changed);
            note.bodyChanged.connect(changed);
            note.urgencyChanged.connect(changed);
            note.appNameChanged.connect(changed);
            const observedActions = new Map();
            note.actionsChanged.connect(() => {
                center.watchActionLabels(note, observedActions);
                changed();
            });
            center.watchActionLabels(note, observedActions);
            note.residentChanged.connect(changed);
            note.transientChanged.connect(changed);
            note.expireTimeoutChanged.connect(changed);
            note.appIconChanged.connect(changed);
            note.desktopEntryChanged.connect(changed);
            note.imageChanged.connect(changed);
            center.enqueueNote(note);
        }
    }
}
