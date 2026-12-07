.pragma library

// Desktop widget placement. Pure, so the board and the headless tests share it.
// Cards keep the user's order and flow down a column, then into the next one.
// A card is either placed whole inside the limit or left out; never cut.

// heights: card heights in order. Returns {ok, columns, positions: [{column, y}], height}.
function flow(heights, limit, columns, gap, allowPartial) {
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
            if (allowPartial) break;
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
// Returns {shown: [id], omitted: [id], columns, positions: {id: {column, y}}, height}.
function fit(ids, heights, limit, maxColumns, gap) {
    var shown = ids.filter(function (id) { return (heights[id] || 0) <= limit; });
    // Once flow fails, every longer prefix also fails. Retain the positions
    // already computed instead of repacking progressively shorter prefixes.
    var result = flow(shown.map(function (id) { return heights[id] || 0; }),
        limit, Math.max(1, Math.floor(maxColumns)), gap, true);
    if (result.positions.length < shown.length) shown = shown.slice(0, result.positions.length);
    var positions = {};
    shown.forEach(function (id, index) { positions[id] = result.positions[index]; });
    return {
        shown: shown,
        omitted: ids.filter(function (id) { return shown.indexOf(id) < 0; }),
        columns: result.columns,
        positions: positions,
        height: result.height
    };
}

function maxColumns(width, columnWidth, gap) {
    if (!(width > 0) || !(columnWidth > 0)) return 1;
    return Math.max(1, Math.floor((width + gap) / (columnWidth + gap)));
}
