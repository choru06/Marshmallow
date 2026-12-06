// SPDX-License-Identifier: MIT
.pragma library

// Pure wording for the D-day widget. Dates are civil {year, month, day}
// objects (as CivilDate.parseIso returns); days is the signed difference.
var weekdayNames = ["일요일", "월요일", "화요일", "수요일", "목요일", "금요일", "토요일"];

function fullDate(value) {
    if (!value) return "";
    var weekday = new Date(Date.UTC(value.year, value.month - 1, value.day)).getUTCDay();
    return value.year + "년 " + value.month + "월 " + value.day + "일 " + weekdayNames[weekday];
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
