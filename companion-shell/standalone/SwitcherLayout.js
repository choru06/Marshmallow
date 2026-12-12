// SPDX-License-Identifier: MIT
.pragma library

// Keep the familiar desktop card when it fits. Work in logical pixels; only
// decorations and the optional header yield before the 48px touch target.
function metrics(width, height, bodySize, controlSize, count, captionSize = 13, hasContext = false) {
    const w = Math.max(0, Math.floor(width));
    const h = Math.max(0, Math.floor(height));
    // Even the outer margins must yield if they would steal the minimum hit area.
    const maxWidth = w - 2 * Math.min(48, Math.floor(w * 0.05), Math.max(0, Math.floor((w - 48) / 2)));
    const maxHeight = h - 2 * Math.min(24, Math.floor(h * 0.05), Math.max(0, Math.floor((h - 48) / 2)));
    const pad = Math.min(16, Math.max(0, Math.floor((Math.min(maxWidth, maxHeight) - 48) / 4)));
    const innerHeight = Math.max(0, maxHeight - 2 * pad);
    const desiredHeader = Math.ceil((bodySize + 1) * 1.5);
    const headerHeight = count && innerHeight >= desiredHeader + 8 + 48 ? desiredHeader : 0;
    const headerGap = headerHeight ? 8 : 0;
    const innerWidth = Math.max(0, maxWidth - 2 * pad);
    const available = innerHeight - headerHeight - headerGap;
    const gap = 12;
    const cardWidth = Math.min(168, innerWidth);
    // Below two full cards, spend the available height on whole rows.
    // Keep the single-card fallback on very short or very thin outputs.
    if (count > 1 && innerWidth >= 144 && innerWidth < 2 * cardWidth + gap) {
        const titleHeight = Math.ceil(controlSize * 1.4);
        const contextHeight = Math.ceil(captionSize * 1.4);
        const rowHeight = Math.max(48, titleHeight + contextHeight + 16);
        const rowGap = 4;
        const visibleRows = Math.min(count, 7, Math.floor((available + rowGap) / (rowHeight + rowGap)));
        if (visibleRows >= 2) {
            const stripHeight = visibleRows * (rowHeight + rowGap) - rowGap;
            return {stacked: true, pad, gap: rowGap, panelWidth: maxWidth,
                panelHeight: stripHeight + 2 * pad + headerHeight + headerGap,
                headerHeight, headerGap, stripHeight, cardWidth: innerWidth, cardHeight: rowHeight,
                // The leading icon shares the text band's height.
                cardInset: 8, leadingIconSize: innerWidth < 216 ? 32 : 40, iconSize: 0, iconGap: 0,
                titleHeight, titleLines: 1, contextHeight, contextGap: 0,
                badgeHeight: 0, badgeBand: 0, showBadge: false};
        }
    }
    const cardHeight = Math.min(184, available);
    const panelWidth = count ? Math.min(maxWidth, count * (cardWidth + gap) - gap + 2 * pad)
        : Math.min(maxWidth, 360);
    const line = Math.max(1, Math.ceil(controlSize * 1.5));
    const panelHeight = count ? cardHeight + 2 * pad + headerHeight + headerGap
        : Math.min(maxHeight, Math.max(96, 2 * pad + 2 * line));
    const cardInset = Math.min(12, Math.floor(cardWidth / 8), Math.max(0, Math.floor((cardHeight - line) / 2)));
    const contentHeight = Math.max(0, cardHeight - 2 * cardInset);
    // Reserve a separate band only when the full-size icon and both title
    // lines still fit. Otherwise keep the active state in the title itself.
    const badgeHeight = Math.max(22, Math.ceil(captionSize * 1.5) + 4);
    const showBadge = cardWidth >= 140 && cardHeight >= 170
        && contentHeight >= badgeHeight + 4 + 72 + 10 + 2 * line;
    const badgeBand = showBadge ? badgeHeight + 4 : 0;
    const bodyHeight = contentHeight - badgeBand;
    // Context is secondary: reserve a separate line only when the title can
    // still occupy two lines. It may shrink the icon, not the hit target.
    const contextLine = Math.max(1, Math.ceil(captionSize * 1.5));
    const contextHeight = hasContext && cardWidth >= 96 && bodyHeight >= 2 * line + 4 + contextLine
        ? contextLine : 0;
    const contextGap = contextHeight ? 4 : 0;
    const titleBodyHeight = Math.max(0, bodyHeight - contextHeight - contextGap);
    const candidateIcon = Math.min(72, cardWidth - 2 * cardInset, titleBodyHeight - 2 * line - 10);
    const iconSize = candidateIcon >= 24 ? candidateIcon : 0;
    const iconGap = iconSize ? 10 : 0;
    const titleHeight = Math.min(2 * line, Math.max(0, titleBodyHeight - iconSize - iconGap));
    const titleLines = Math.max(1, Math.min(2, Math.floor(titleHeight / line)));
    return {stacked: false, pad, gap, panelWidth, panelHeight, headerHeight, headerGap,
        stripHeight: cardHeight, cardWidth, cardHeight,
        cardInset, iconSize, iconGap, titleHeight, titleLines,
        badgeHeight, badgeBand, showBadge, contextHeight, contextGap};
}

function cardTitle(title, active, showBadge, inlineContext = "") {
    const primary = active && !showBadge ? "지금 · " + title : title;
    // On a short output the label may elide; the title is the primary
    // identity and must precede optional workspace/output context.
    return inlineContext ? primary + " · " + inlineContext : primary;
}

// Capture a tap at press time. A membership change may reposition cards
// under a stationary finger, even when the original window survives.
function cardPressIntent(row, rows, revision) {
    if (!row || row.revision !== revision
            || !rows.some(candidate => sameWindow(candidate, row) && candidate.revision === revision)) return null;
    return {id: row.id, appId: row.appId, rows: rows, revision: revision};
}
function cardPressMatches(intent, row, rows, revision) {
    return !!intent && intent.rows === rows && intent.revision === revision
        && sameWindow(intent, row) && row.revision === revision;
}


// Workspace names come from the existing monitor workspace list; an older
// Hyprland snapshot may expose only a verified numbered workspace instead.
function windowContext(row, workspaceName) {
    if (!row) return "";
    const workspace = typeof workspaceName === "string" && workspaceName.trim() ? workspaceName.trim()
        : Number.isInteger(row.workspace) && row.workspace >= 1 && row.workspace <= 9999 ? String(row.workspace) : "";
    const output = typeof row.output === "string" ? row.output.trim() : "";
    return [row.minimized === true ? "최소화" : "", workspace ? "작업 공간 " + workspace : "", output]
        .filter(Boolean).join(" · ");
}

// Position of the selected window in the frozen list, not the viewport.
// A minimum visible mark supports long lists without extending off the rail.
function selectionMarker(width, count, index, mirrored) {
    if (!Number.isFinite(width) || width <= 0 || !Number.isInteger(count) || count < 2
            || !Number.isInteger(index) || index < 0 || index >= count)
        return {x: 0, width: 0};
    const markerWidth = Math.min(width, Math.max(4, width / count));
    const fraction = (mirrored ? count - 1 - index : index) / (count - 1);
    return {x: (width - markerWidth) * fraction, width: markerWidth};
}

// Index only unambiguous string identities. A duplicate cannot be safely
// activated, even if both rows claim the same application.
function windowIndex(rows) {
    const index = new Map();
    // Most snapshots contain only unique IDs. Track the exceptional
    // duplicates separately, without a second traversal of the whole Map.
    let duplicates = null;
    for (const row of rows) {
        const id = row && row.id;
        if (typeof id !== "string" || !id) continue;
        if (duplicates && duplicates.has(id)) continue;
        if (index.has(id)) {
            if (!duplicates) duplicates = new Set();
            duplicates.add(id);
            index.delete(id);
        } else {
            index.set(id, row);
        }
    }
    return index;
}

function sameWindow(a, b) {
    return !!a && !!b && a.id === b.id && a.appId === b.appId;
}

// The monitor publishes immutable snapshots. Keep only compact identities,
// not full window records, and discard observed replacements and closures.
function updateRecent(recent, rows) {
    const index = windowIndex(rows);
    const active = rows.find(row => row && row.active === true && index.get(row.id) === row);
    const next = recent.filter(row => sameWindow(row, index.get(row.id))
        && (!active || row.id !== active.id));
    if (active) next.unshift({id: active.id, appId: active.appId});
    return next.length === recent.length && next.every((row, i) => sameWindow(row, recent[i]))
        ? recent : next;
}

// MRU IDs are unique. Consume ranked rows directly and append unseen rows
// in compositor order; no comparison sort or per-window workspace scan.
function orderedWindows(rows, recentIds) {
    const index = windowIndex(rows);
    const ordered = [];
    for (const id of recentIds) {
        if (!index.has(id)) continue;
        ordered.push(index.get(id));
        index.delete(id);
    }
    for (const row of index.values()) ordered.push(row);
    return ordered;
}

function workspaceLabels(workspaces) {
    const labels = new Map();
    for (const ws of workspaces)
        if (!labels.has(ws.id)) labels.set(ws.id, ws.name || String(ws.index));
    return labels;
}

function liveWindow(rows, target) {
    if (!target) return null;
    let match = null;
    for (const row of rows) {
        if (!row || row.id !== target.id) continue;
        if (match || !sameWindow(row, target)) return null;
        match = row;
    }
    return match;
}

function pruneWindows(frozen, rows) {
    const index = windowIndex(rows);
    return frozen.filter(row => sameWindow(row, index.get(row.id)));
}
