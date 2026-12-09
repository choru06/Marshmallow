.pragma library

// Desktop widget placement. Pure, so the board and the headless tests share it.
// Cards keep the user's order and flow down a column, then into the next one.
// A card is either placed whole inside the limit or left out; never cut.

// heights: card heights in order. Returns {ok, columns, positions: [{column, y}], height}.
function flow(heights, limit, columns, gap, prefix = false) {
    var positions = [];
    var column = 0;
    var y = 0;
    var tallest = 0;
    for (var i = 0; i < heights.length; i++) {
        var h = Math.max(0, heights[i]);
        if (y > 0 && y + gap + h > limit) {
            column += 1;
            y = 0;
        }
        if (column >= columns || h > limit) {
            if (prefix) break;
            return {ok: false, columns: columns, positions: [], height: 0};
        }
        var top = y > 0 ? y + gap : 0;
        positions.push({column: column, y: top});
        y = top + h;
        tallest = Math.max(tallest, y);
    }
    return {ok: true, columns: positions.length ? positions[positions.length - 1].column + 1 : 1,
        positions: positions, height: tallest};
}

// Flow fills each column in order before opening another, so one pass already
// gives the fewest columns for any number of cards.
function pack(heights, limit, maxColumns, gap) {
    var result = flow(heights, limit, Math.max(1, Math.floor(maxColumns)), gap);
    return result.ok ? result : null;
}

// Fit ids with heights[id]. Cards that can never fit go first; after that the
// last cards in the user's order are left out until the rest fit.
// Returns {shown, omitted, columns, positions, heights, height}; optional
// firstHeights accounts for the first visible card's settings affordance.
function fit(ids, heights, limit, maxColumns, gap, firstHeights) {
    var eligible = [], sizes = [];
    for (const id of ids) {
        // The settings affordance belongs to the first placed card. Decide
        // its height before selecting that card, never from last frame's owner.
        const height = eligible.length === 0 && firstHeights && Number.isFinite(firstHeights[id])
            ? firstHeights[id] : heights[id];
        // An unmeasured card must not consume a slot or acquire a zero-height hit region.
        if (Number.isFinite(height) && height > 0 && height <= limit) {
            eligible.push(id);
            sizes.push(height);
        }
    }
    // Greedy flow is prefix-stable: once a card cannot fit, no longer
    // prefix can fit either. Keep the placed prefix instead of repacking.
    var result = flow(sizes, limit, Math.max(1, Math.floor(maxColumns)), gap, true);
    var shown = eligible.slice(0, result.positions.length);
    var positions = {}, placedHeights = {};
    shown.forEach(function (id, index) {
        positions[id] = result.positions[index];
        placedHeights[id] = sizes[index];
    });
    var shownKeys = new Set(shown);
    return {
        shown: shown,
        omitted: ids.filter(function (id) { return !shownKeys.has(id); }),
        columns: result.columns,
        positions: positions,
        heights: placedHeights,
        height: result.height
    };
}

function maxColumns(width, columnWidth, gap) {
    if (!(width > 0) || !(columnWidth > 0)) return 1;
    return Math.max(1, Math.floor((width + gap) / (columnWidth + gap)));
}

// Density, width and column budget are independent. Preserve legacy defaults.
function columnGeometry(width, compact, widthChoice, spacingChoice, columnLimit) {
    var preferred = widthChoice === "wide" ? (compact ? 352 : 420)
        : widthChoice === "narrow" ? (compact ? 300 : 328) : (compact ? 300 : 368);
    var gap = spacingChoice === "tight" ? 8 : spacingChoice === "airy" ? 20 : 12;
    var available = Number.isFinite(width) ? Math.max(0, width) : 0;
    var column = Math.min(available, preferred);
    var allowed = maxColumns(available, column, gap);
    if ([1, 2, 3].indexOf(columnLimit) >= 0) allowed = Math.min(allowed, columnLimit);
    return {width: column, gap: gap, columns: allowed};
}
// Mirror only the physical coordinates, never logical priority or membership.
function physicalPositions(result, width, gap, alignRight, alignBottom) {
    var columnHeights = [], positions = {};
    for (const id of result.shown) {
        var slot = result.positions[id];
        columnHeights[slot.column] = Math.max(columnHeights[slot.column] || 0, slot.y + result.heights[id]);
    }
    for (const id of result.shown) {
        var slot = result.positions[id];
        var column = alignRight ? result.columns - 1 - slot.column : slot.column;
        positions[id] = {x: column * (width + gap),
            y: slot.y + (alignBottom ? result.height - columnHeights[slot.column] : 0)};
    }
    return positions;
}

// Publish only measured rectangles and widget identifiers, never their
// text, time, weather, account details or live widget objects.
function screenReport(result, positions, columnWidth, gap, availableWidth, availableHeight,
                      alignRight, alignBottom, compact, autoCompact) {
    var width = Number.isFinite(availableWidth) ? Math.max(0,availableWidth) : 0;
    var height = Number.isFinite(availableHeight) ? Math.max(0,availableHeight) : 0;
    var boardWidth = result.shown.length ? result.columns * columnWidth + (result.columns-1)*gap : 0;
    var offsetX = alignRight ? Math.max(0,width-boardWidth) : 0;
    var offsetY = alignBottom ? Math.max(0,height-result.height) : 0;
    return {width:width,height:height,columns:result.shown.length ? result.columns : 0,
        compact:compact === true,autoCompact:autoCompact === true,
        cards:result.shown.map(function (id) {
            return {id:id,x:offsetX+positions[id].x,y:offsetY+positions[id].y,
                width:columnWidth,height:result.heights[id]};
        }),omitted:result.omitted.slice()};
}

// Layout and overflow describe the same measured frame. Publish them from
// one owner-checked snapshot, retaining an ownership watermark even when no
// card fits or an output disappears. Output names are runtime-only keys.
function emptyReportState() {
    return {owners:Object.create(null),layouts:Object.create(null),overflow:Object.create(null)};
}

function updateReport(state, screen, report, owner, release = false) {
    const token = owner === undefined ? 0 : owner;
    if (typeof screen !== "string" || !screen || !Number.isSafeInteger(token) || token < 0)
        return state;
    const current = Object.prototype.hasOwnProperty.call(state.owners,screen)
        ? state.owners[screen] : null;
    if (release) {
        if (!current || current.token !== token || current.retired) return state;
    } else if (current && (token < current.token || (token === current.token && current.retired))) {
        return state;
    }

    const next = {
        owners:Object.assign(Object.create(null),state.owners),
        layouts:Object.assign(Object.create(null),state.layouts),
        overflow:Object.assign(Object.create(null),state.overflow)
    };
    next.owners[screen] = {token:token,retired:release};
    if (!release && report) {
        next.layouts[screen] = report;
        if (Array.isArray(report.omitted) && report.omitted.length)
            next.overflow[screen] = report.omitted.slice();
        else delete next.overflow[screen];
    } else {
        delete next.layouts[screen];
        delete next.overflow[screen];
    }
    return next;
}

// Quantize sub-pixel layout jitter, retaining shape and membership only.
// No text or activity state is needed for an automatic density re-probe.
function measurementKey(ids, heights, firstHeights) {
    function value(number) { return Number.isFinite(number) ? Math.round(number*2)/2 : null; }
    return JSON.stringify(ids.slice().sort().map(function(id) {
        return [id,value(heights[id]),value(firstHeights[id])];
    }));
}

// QRegion accepts integer logical pixels. Round outwards, clip to the actual
// surface, and reject empty/non-finite geometry rather than stealing input.
function pixelInputRect(rect, surfaceWidth, surfaceHeight) {
    const empty = {x:0,y:0,width:0,height:0};
    if (!rect || ![rect.x,rect.y,rect.width,rect.height,surfaceWidth,surfaceHeight].every(Number.isFinite)
            || rect.width <= 0 || rect.height <= 0 || surfaceWidth <= 0 || surfaceHeight <= 0)
        return empty;
    const right = rect.x + rect.width, bottom = rect.y + rect.height;
    if (!Number.isFinite(right) || !Number.isFinite(bottom)) return empty;
    const x = Math.max(0,Math.floor(rect.x)), y = Math.max(0,Math.floor(rect.y));
    const r = Math.min(Math.floor(surfaceWidth),Math.ceil(right));
    const b = Math.min(Math.floor(surfaceHeight),Math.ceil(bottom));
    return r > x && b > y ? {x:x,y:y,width:r-x,height:b-y} : empty;
}
