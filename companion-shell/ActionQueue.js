.pragma library

// Consecutive writes to the same setting can share a slot. Relative changes
// and toggles keep their order, including when the queue is full.
function append(queue, verb, argument, limit, nativeEpoch) {
    // Session and power-mode choices require an immediate, explicit request.
    if (verb === "session" || verb === "power-profile" || verb === "wifi-disconnect") return null;
    const result = queue.slice();
    const latest = result.length ? result[result.length - 1] : null;
    const absolute = (action, value) => action === "volume" || action === "mic-volume" || action === "brightness" || action === "set-sink"
        || ((action === "wifi" || action === "bluetooth" || action === "dnd") && ["on", "off"].includes(value))
        || (action === "mic" && ["mute", "unmute"].includes(value));
    // Retain dispatch provenance when a queued native gesture is coalesced.
    // Untagged entries preserve the existing CLI queue format.
    const tagged = (typeof nativeEpoch === "string" && nativeEpoch !== "")
        || (nativeEpoch && typeof nativeEpoch === "object");
    const entry = tagged ? [verb, argument, nativeEpoch] : [verb, argument];
    // A CLI entry is an ordering barrier, not a native service write.
    // Coalescing across that boundary would let the parallel dispatcher
    // bypass earlier work and discard a gesture intended for another route.
    // Audio keeps its QObject provenance and direction-specific epoch.
    // Different provider lifetimes are not the same slot. Audio also
    // remains a global ordering barrier in nextIndex.
    const sameRoute = latest && typeof latest[2] === typeof entry[2]
        && (typeof entry[2] === "object" ? (latest[2].state === entry[2].state
            && latest[2].node === entry[2].node && latest[2].epoch === entry[2].epoch)
            : latest[2] === entry[2]);
    if (latest && latest[0] === verb && sameRoute
            && absolute(verb, argument) && absolute(verb, latest[1]))
        result[result.length - 1] = entry;
    else if (result.length < limit)
        result.push(entry);
    else
        return null;
    return result;
}

// A native write queued against a retired service must not be dispatched
// through a different daemon or silently become a legacy CLI write.
function retiredNative(entry, epoch, available) {
    return typeof entry[2] === "string" && (entry[2] !== epoch || !available);
}

// Only a contiguous prefix of tagged native D-Bus writes may run out of
// global order. Keep the first gesture per service and stop at any legacy
// or non-device action: its ordering is still part of the CLI contract.
function nextIndex(entries, parallel, serviceOf, ready) {
    if (!entries.length) return -1;
    if (ready(entries[0])) return 0;
    if (!parallel || typeof entries[0][2] !== "string") return -1;
    const seen = new Set();
    for (let i = 0; i < entries.length; i++) {
        const entry = entries[i];
        if (typeof entry[2] !== "string") break;
        const service = serviceOf(entry[0]);
        if (!service) break;
        if (seen.has(service)) continue;
        seen.add(service);
        if (i !== 0 && ready(entry)) return i;
    }
    return -1;
}

function response(text) {
    try {
        const data = JSON.parse(text);
        if (data && typeof data === "object" && !Array.isArray(data) && typeof data.ok === "boolean")
            return data;
    } catch (_) {}
    return {ok: false};
}

// What the shell knows about this session after a `capabilities` answer.
// KDE services can still be starting at login, so a later answer only adds:
// a feature that was found is never turned off, and malformed fields are ignored.
function capabilities(previous, answer, standalone) {
    const known = previous || {};
    const names = list => Array.isArray(list) ? list.filter(item => typeof item === "string") : [];
    const before = key => names(known[key]);
    const value = answer && answer.ok === true && answer.value && typeof answer.value === "object"
        && !Array.isArray(answer.value) ? answer.value : {};
    const union = key => Array.from(new Set(before(key).concat(names(value[key]))));
    const result = {
        shortcuts: union("shortcuts"),
        homeAction: typeof value.homeAction === "string" && value.homeAction ? value.homeAction
            : typeof known.homeAction === "string" ? known.homeAction : "",
        modules: union("modules"),
        // Standalone permissions are revocable. A failed or malformed
        // probe must not leave a stale logout/suspend capability advertised.
        session: standalone ? Array.from(new Set(names(value.session).filter(name=>["lock","logout","suspend"].includes(name)))) : union("session"),
        // Inspection is not permission to execute. Do not keep a reason
        // from the previous probe or mix it into the action allowlist.
        sessionBlocked: standalone === true ? Array.from(new Set(names(value.sessionBlocked)
            .filter(name => name === "reboot" || name === "poweroff"))) : [],
        // Standalone only, revocable like session: the managed-session suspend
        // permission that the Marshmallow lock uses without swaylock.
        nativeSuspend: standalone === true && value.nativeSuspend === true,
        capture: known.capture === true || value.capture === true,
        pairing: known.pairing === true || value.pairing === true,
        windowState: known.windowState === true || value.windowState === true,
        notifications: known.notifications === true || value.notifications === true
    };
    // The helper lists the probes that got no answer yet ("pending"), as
    // opposed to a feature that is absent. An older helper does not, and then
    // the shortcuts from kglobalaccel, the last service to be ready at login,
    // decide. A failed or malformed answer is never complete.
    const answered = answer && answer.ok === true && value === answer.value;
    const pending = answered && Array.isArray(value.pending) ? value.pending : null;
    result.complete = !answered ? false
        : pending !== null ? pending.length === 0
        : result.shortcuts.length > 0 && result.homeAction !== "";
    return result;
}
