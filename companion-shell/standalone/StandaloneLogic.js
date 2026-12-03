// SPDX-License-Identifier: MIT
.pragma library

// Never preserve stale compositor state after a failed or malformed record.
function decode(line) {
    try {
        const v = JSON.parse(String(line));
        if (!v || v.version !== 1 || v.backend !== "hyprland" || v.ok !== true ||
                !Array.isArray(v.windows) || !Array.isArray(v.outputs) ||
                !Array.isArray(v.capabilities) || !v.capabilities.includes("window-list"))
            return null;
        const counts = Object.create(null), seen = Object.create(null);
        let active = null;
        for (const row of v.windows) {
            if (!row || typeof row.id !== "string" || !/^0x[0-9a-fA-F]+$/.test(row.id) ||
                    seen[row.id] || typeof row.appId !== "string" ||
                    !(row.output === null || typeof row.output === "string") ||
                    typeof row.active !== "boolean") return null;
            seen[row.id] = true;
            if (row.appId) counts[row.appId] = (counts[row.appId] || 0) + 1;
            if (row.active) {
                if (active !== null) return null;
                active = row;
            }
        }
        return {appIds: Object.keys(counts).sort(), appCounts: counts,
                activeAppId: active ? active.appId : "", activeOutput: active ? active.output || "" : ""};
    } catch (_) { return null; }
}
