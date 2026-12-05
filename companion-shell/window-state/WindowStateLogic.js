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
                || !Number.isInteger(screen.windows) || screen.windows < 0 || screen.windows >= 100000)
            return null;
        screens[name] = {maximized: screen.maximized, fullscreen: screen.fullscreen, windows: screen.windows};
    }
    return { ok: true, showingDesktop: data.showingDesktop, screens: screens };
}

// What one screen's shell surfaces follow. KWin's report covers every visible window on
// that screen's current desktop and activity, so keyboard focus does not change it.
// Without the report, fall back to the active task alone.
function screenState(feed, screenName, fallback) {
    if (feed && feed.ready === true) {
        const screen = feed.showingDesktop === true || !feed.screens
            || !Object.prototype.hasOwnProperty.call(feed.screens, screenName) ? null : feed.screens[screenName];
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
