.pragma library

// Desktop widget placement. Pure, so the board and the headless tests share it.
// Cards keep the user's order and flow down a column, then into the next one.
// A card is either placed whole inside the limit or left out; never cut.

// heights: card heights in order. Returns {ok, columns, positions: [{column, y}], height}.
function flow(heights, limit, columns, gap) {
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
        if (column >= columns || h > limit) return {ok: false, columns: columns, positions: [], height: 0};
        var top = y > 0 ? y + gap : 0;
        positions.push({column: column, y: top});
        y = top + h;
        tallest = Math.max(tallest, y);
    }
    return {ok: true, columns: heights.length ? column + 1 : 1, positions: positions, height: tallest};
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
    var shown = [], positions = {}, seen = new Set();
    var columns = Math.max(1, Math.floor(maxColumns));
    var column = 0, y = 0, tallest = 0;
    // A greedy prefix cannot become feasible by appending another card.
    // Skip oversized cards, then stop at the first capacity failure instead
    // of repeatedly packing and discarding one card from the tail.
    for (var i = 0; i < ids.length; ++i) {
        var id = ids[i], raw = heights[id] || 0;
        if (!(raw <= limit)) continue;
        var h = Math.max(0, raw);
        var nextColumn = column, top = y > 0 ? y + gap : 0;
        if (y > 0 && top + h > limit) {
            nextColumn += 1;
            top = 0;
        }
        if (nextColumn >= columns || h > limit) break;
        column = nextColumn;
        shown.push(id);
        seen.add(id);
        positions[id] = {column: column, y: top};
        y = top + h;
        tallest = Math.max(tallest, y);
    }
    return {
        shown: shown,
        omitted: ids.filter(function (id) { return !seen.has(id); }),
        columns: shown.length ? column + 1 : 1,
        positions: positions,
        height: tallest
    };
}

function maxColumns(width, columnWidth, gap) {
    if (!(width > 0) || !(columnWidth > 0)) return 1;
    return Math.max(1, Math.floor((width + gap) / (columnWidth + gap)));
}
