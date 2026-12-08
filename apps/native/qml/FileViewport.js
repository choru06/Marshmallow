.pragma library

// GridView can have a nonzero origin and transient content geometry after
// a model/layout change. At a settled boundary, the item count is authoritative.
function thumbnailRange(count, width, height, cellWidth, cellHeight,
                        contentY, originY, atBeginning, atEnd) {
    if (!Number.isInteger(count) || count <= 0 ||
            ![width, height, cellWidth, cellHeight].every(v => Number.isFinite(v) && v > 0))
        return [0, 0];
    const columns = Math.max(1, Math.floor(width / cellWidth));
    const bottom = Math.max(0, Math.ceil(count / columns) * cellHeight - height);
    let top;
    if (atBeginning && atEnd) top = 0;
    else if (atEnd) top = bottom;
    else if (atBeginning) top = 0;
    else if (!Number.isFinite(contentY) || !Number.isFinite(originY)) return [0, 0];
    else top = Math.min(bottom, Math.max(0, contentY - originY));
    return [Math.floor(top / cellHeight) * columns,
            Math.min(count, Math.ceil((top + height) / cellHeight) * columns)];
}
