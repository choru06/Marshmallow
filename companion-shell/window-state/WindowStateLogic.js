// SPDX-License-Identifier: MIT
.pragma library

// One line from windowstate.py, or null when the line is not a usable report.
function parseLine(text) {
    let data;
    try {
        const line = String(text);
        if (line.length > 256 * 1024) return null;
        data = JSON.parse(line);
    } catch (error) {
        return null;
    }
    if (!data || typeof data !== "object" || Array.isArray(data) || typeof data.ok !== "boolean")
        return null;
    if (!data.ok)
        return { ok: false, error: typeof data.error === "string" && data.error ? data.error : "unavailable" };
    if (!data.screens || typeof data.screens !== "object" || Array.isArray(data.screens))
        return null;
    if (typeof data.showingDesktop !== "boolean") return null;
    const names = Object.keys(data.screens);
    if (names.length > 64) return null;
    const screens = Object.create(null);
    for (const name of names) {
        const screen = data.screens[name];
        if (!name.length || name.length > 128 || !screen || typeof screen !== "object" || Array.isArray(screen)
                || typeof screen.maximized !== "boolean" || typeof screen.fullscreen !== "boolean"
                || !Number.isInteger(screen.windows) || screen.windows < 0 || screen.windows >= 100000
                || (screen.windows === 0 && (screen.maximized || screen.fullscreen)))
            return null;
        screens[name] = {maximized: screen.maximized, fullscreen: screen.fullscreen, windows: screen.windows};
    }
    return { ok: true, showingDesktop: data.showingDesktop, screens: screens };
}

// The output containing a rectangle's centre, else the one it overlaps most.
// This accepts both Qt screen objects and plain test fixtures.
function validRect(rect) {
    return !!rect && Number.isFinite(rect.x) && Number.isFinite(rect.y)
        && Number.isFinite(rect.width) && Number.isFinite(rect.height)
        && rect.width > 0 && rect.height > 0;
}

function outputAt(rect, screens) {
    if (!validRect(rect) || !screens) return "";
    const cx = rect.x + rect.width / 2, cy = rect.y + rect.height / 2;
    let best = "", bestArea = 0;
    for (let i = 0; i < screens.length; ++i) {
        const output = screens[i];
        if (!validRect(output) || typeof output.name !== "string" || !output.name) continue;
        if (cx >= output.x && cx < output.x + output.width && cy >= output.y && cy < output.y + output.height)
            return output.name;
        const w = Math.min(rect.x + rect.width, output.x + output.width) - Math.max(rect.x, output.x);
        const h = Math.min(rect.y + rect.height, output.y + output.height) - Math.max(rect.y, output.y);
        if (w > 0 && h > 0 && w * h > bestArea) { best = output.name; bestArea = w * h; }
    }
    return best;
}

// What one screen's shell surfaces follow. KWin's report covers every visible window on
// that screen's current desktop and activity, so keyboard focus does not change it.
// Without the report, fall back to the active task alone.
function screenState(feed, screenName, fallback) {
    // Missing output is not evidence of an empty output: Qt and KWin can
    // publish topology changes in either order. Show Desktop is session-wide.
    const observed = feed && feed.screens && Object.prototype.hasOwnProperty.call(feed.screens, screenName);
    if (feed && feed.ready === true && (feed.showingDesktop === true || observed)) {
        const screen = feed.showingDesktop === true ? null : feed.screens[screenName];
        const fullscreen = !!screen && screen.fullscreen === true;
        return {
            source: "kwin", steady: true, fullscreen: fullscreen,
            expanded: fullscreen || (!!screen && screen.maximized === true),
            showingDesktop: feed.showingDesktop === true, windows: screen ? screen.windows : 0
        };
    }
    const expanded = !!fallback && fallback.expanded === true;
    return {
        source: "tasks", steady: false, expanded: expanded,
        fullscreen: expanded && fallback.fullscreen === true, showingDesktop: false, windows: -1
    };
}

/** Ordered, exact application identities; one task-model pass, no prototype keys. */
function summarizeApps(count, readId, readAttention) {
    const ids = [], attentionIds = [];
    const counts = Object.create(null), attention = new Set();
    for (let row = 0; row < count; ++row) {
        const id = readId(row);
        if (!id) continue;
        if (!Object.prototype.hasOwnProperty.call(counts, id)) {
            ids.push(id);
            counts[id] = 0;
        }
        counts[id]++;
        if (readAttention(row) && !attention.has(id)) {
            attention.add(id);
            attentionIds.push(id);
        }
    }
    return {ids: ids, counts: counts, attentionIds: attentionIds};
}

function collectAttentionIds(count, readId, readAttention) {
    const ids = new Set();
    for (let row = 0; row < count; ++row) {
        if (!readAttention(row)) continue;
        const id = readId(row);
        if (id) ids.add(id);
    }
    return Array.from(ids);
}

function sameIds(a, b) {
    return a === b || (a.length === b.length && a.every((id, i) => id === b[i]));
}

function sameCounts(a, b) {
    if (a === b) return true;
    const keys = Object.keys(a);
    return keys.length === Object.keys(b).length
        && keys.every(id => Object.prototype.hasOwnProperty.call(b, id) && a[id] === b[id]);
}
