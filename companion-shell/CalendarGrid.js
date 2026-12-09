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
    const leading = (Civil.weekdayNumber(number) - firstWeekday + 7) % 7;
    const startDay = number - leading;
    return {leading: leading, startDay: startDay,
        cells: Array.from({length:42}, (_, i) => Civil.fromDayNumber(startDay + i))};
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
    // Generated grids are read-only, contiguous civil-day slots (including
    // nulls beyond the supported years). Reuse Civil's MIT Gregorian count
    // instead of formatting up to 43 ISO strings for a selection change.
    const day = Civil.dayNumber(value);
    if (day === null) return -1;
    if (Number.isInteger(grid.startDay)) {
        const index = day - grid.startDay;
        if (index < 0 || index >= grid.cells.length) return -1;
        if (Civil.dayNumber(grid.cells[index]) === day) return index;
    }
    // Retain first-match behavior for legacy/non-generated grid objects.
    return grid.cells.findIndex(cell => Civil.dayNumber(cell) === day);
}
