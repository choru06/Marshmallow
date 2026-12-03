// SPDX-License-Identifier: MIT
.pragma library

// One line from windowstate.py, or null when the line is not a usable report.
function parseLine(text) {
    let data;
    try {
        data = JSON.parse(String(text));
    } catch (error) {
        return null;
    }
    if (!data || typeof data !== "object" || Array.isArray(data) || typeof data.ok !== "boolean")
        return null;
    if (!data.ok)
        return { ok: false, error: typeof data.error === "string" && data.error ? data.error : "unavailable" };
    if (!data.screens || typeof data.screens !== "object" || Array.isArray(data.screens))
        return null;
    const screens = {};
    for (const name in data.screens) {
        const screen = data.screens[name];
        if (!screen || typeof screen !== "object")
            continue;
        screens[name] = {
            maximized: screen.maximized === true,
            fullscreen: screen.fullscreen === true,
            windows: Math.max(0, Math.floor(Number(screen.windows) || 0))
        };
    }
    return { ok: true, showingDesktop: data.showingDesktop === true, screens: screens };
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
    if (feed && feed.ready === true) {
        const screen = feed.showingDesktop === true || !feed.screens ? null : feed.screens[screenName];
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
