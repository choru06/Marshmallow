// SPDX-License-Identifier: MIT
.pragma library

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

// Index once per observed running-app snapshot, rather than scanning it
// independently in every visible tile. Preserve the original first-match rule.
function runningIndex(ids, known) {
    const ordered = Array.from(ids || []);
    const direct = new Map();
    const aliases = new Map();
    for (let i = 0; i < ordered.length; ++i) {
        const live = String(ordered[i]).toLowerCase();
        if (!direct.has(live)) direct.set(live, i);
        const entry = known[live];
        if (entry && !aliases.has(entry)) aliases.set(entry, i);
    }
    return {ordered, direct, aliases};
}

function runningId(entry, known, index) {
    if (!entry) return '';
    const own = String(entry.id).toLowerCase();
    const first = Math.min(index.direct.get(own) ?? Infinity,
        index.aliases.get(entry) ?? Infinity, index.aliases.get(known[own]) ?? Infinity);
    return Number.isFinite(first) ? index.ordered[first] || '' : '';
}
