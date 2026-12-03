.pragma library
// UNUSED: nothing imports this file; SettingsSchema.appIds/memoText are the live copies.
// Kept only because start.sh lists it; remove both together.

// Keep the first spelling/order used by the desktop entry, but do not spend
// scarce dock/recent slots on duplicate IDs or malformed saved values.
function applicationIds(values, fallback, limit) {
    if (!Array.isArray(values)) return fallback.slice();
    const seen = Object.create(null);
    const result = [];
    for (const id of values) {
        if (typeof id !== "string" || !/^[\w.-]{1,120}$/.test(id)) continue;
        if (seen[id]) continue;
        seen[id] = true;
        result.push(id);
        if (result.length >= limit) break;
    }
    return result;
}

// QML edit positions use UTF-16. Preserve that limit without persisting a
// dangling high surrogate when an emoji straddles the final position.
function memoText(value) {
    if (typeof value !== "string") return "";
    let end = Math.min(2000, value.length);
    const last = value.charCodeAt(end - 1);
    if (end < value.length && last >= 0xd800 && last <= 0xdbff) end--;
    return value.slice(0, end);
}
