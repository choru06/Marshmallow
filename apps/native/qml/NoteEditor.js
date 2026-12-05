.pragma library

// Python's storage limit counts Unicode code points, not QString/JS UTF-16 units.
function characterCount(text) {
    let count = 0;
    for (const character of text) count += 1;
    return count;
}

// TextEdit.select() uses UTF-16 positions. Keep the original text and query
// unchanged, so case folding or normalization never shifts a selection.
function matchStarts(text, query) {
    const positions = [];
    if (!query.length) return positions;
    let offset = 0;
    while (offset <= text.length - query.length) {
        const found = text.indexOf(query, offset);
        if (found < 0) break;
        positions.push(found);
        offset = found + query.length;
    }
    return positions;
}

function stepMatch(count, current, direction) {
    if (!count) return -1;
    if (current < 0 || current >= count) return direction < 0 ? count - 1 : 0;
    return (current + (direction < 0 ? -1 : 1) + count) % count;
}

// Qt's text setters skip identical strings. Force a real replacement when a
// loaded/discarded document happens to have the same text and undo history.
function resetText(control, value) {
    if (control.text === value && (control.canUndo || control.canRedo))
        control.text = value.length ? "" : " ";
    control.text = value;
}
