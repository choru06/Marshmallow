// SPDX-License-Identifier: MIT
.pragma library
.import "CivilDate.js" as Civil

// Calendar cells are civil days, independent of the local Date normalization.
// Invalid cells beyond the public year range are blank, not duplicated dates.
function monthGrid(year, month, firstWeekday) {
    const first = {year: year, month: month, day: 1};
    const number = Civil.dayNumber(first);
    if (number === null || !Number.isInteger(firstWeekday) || firstWeekday < 0 || firstWeekday > 6)
        return {leading: 0, cells: []};
    const leading = (Civil.weekday(first) - firstWeekday + 7) % 7;
    return {leading: leading, cells: Array.from({length:42}, (_, i) => Civil.fromDayNumber(number - leading + i))};
}
function localDate(value) {
    if (!Civil.valid(value)) return null;
    const date = new Date(0);
    // Set noon before setting the destination day: avoid a transient
    // midnight DST normalization. A wholly skipped civil day remains invalid.
    date.setHours(12, 0, 0, 0);
    date.setFullYear(value.year, value.month - 1, value.day);
    return Civil.formatIso(Civil.fromLocalDate(date)) === Civil.formatIso(value) ? date : null;
}
function selectionIndex(grid, value) {
    const iso = Civil.formatIso(value);
    if (!iso) return -1;
    return grid.cells.findIndex(cell => Civil.formatIso(cell) === iso);
}
