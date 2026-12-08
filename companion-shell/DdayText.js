// SPDX-License-Identifier: MIT
.pragma library
.import "CivilDate.js" as CivilDate

// Pure wording for the D-day widget. Dates are civil {year, month, day}
// objects (as CivilDate.parseIso returns); days is the signed difference.
function fullDate(value) {
    // Reuse the civil-date implementation, including years 1–99 and validation.
    return CivilDate.fullLabel(value);
}

function weekHint(days) {
    if (days === null || days === undefined) return "";
    var span = Math.abs(days);
    if (span < 7) return "";
    return "약 " + Math.round(span / 7) + "주 " + (days > 0 ? "남음" : "지남");
}

function sentence(title, days) {
    if (days === null || days === undefined) return "";
    if (days === 0) return title + " 당일입니다";
    if (days > 0) return title + "까지 " + days + "일 남았습니다";
    return title + "부터 " + (-days) + "일 지났습니다";
}
