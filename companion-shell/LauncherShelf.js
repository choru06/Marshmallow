// SPDX-License-Identifier: MIT
.pragma library
.import "DockEntries.js" as Dock

// Content width excludes the tile's 8px padding. Leave the menu's 48px
// target (40px inside content) and a four-pixel gap beside the icon.
function geometry(width) {
    width = Number.isFinite(width) ? Math.max(0, width) : 0;
    const iconSize = Math.max(0, Math.min(56, Math.floor(width - 44)));
    const iconX = Math.max(0, Math.min(Math.round((width - iconSize) / 2) - 8, width - 44 - iconSize));
    const shelfWidth = Math.min(width, iconSize + 12);
    const shelfX = Math.max(0, Math.min(width - shelfWidth, iconX + (iconSize - shelfWidth) / 2));
    return {iconSize, iconX, shelfWidth, shelfX, showShelf: iconSize >= 32};
}

// Resolve each compositor ID through the same unambiguous catalogue as
// the dock. Index the resolved desktop ID, not its folded spelling or the
// wrapper object's identity (QML may expose a different wrapper).
function runningIndex(ids, known, exact) {
    const first = new Map();
    for (const raw of ids || []) {
        if (typeof raw !== "string" || !raw) continue;
        const entry = Dock.resolveEntry(raw, known, exact);
        if (!entry || typeof entry.id !== "string" || !entry.id || first.has(entry.id)) continue;
        first.set(entry.id, raw);
    }
    return first;
}

function runningId(entry, known, index) {
    return entry && typeof entry.id === "string" ? index.get(entry.id) || "" : "";
}
