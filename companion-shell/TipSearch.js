.pragma library
// SPDX-License-Identifier: MIT
// Search the beginner guide tips ([symbol, title, body]) the same way the theme
// gallery and window finder search: NFKC (which also composes decomposed Hangul),
// case-insensitive, and every space-separated word must appear.

function normalize(value) {
    return String(value === undefined || value === null ? "" : value).normalize("NFKC").toLowerCase();
}

function terms(query) {
    return normalize(query).trim().split(/\s+/).filter(Boolean);
}

function matches(tip, words) {
    if (!Array.isArray(tip)) return false;
    var haystack = normalize(tip[1] + " " + tip[2]);
    return words.every(function (word) { return haystack.indexOf(word) >= 0; });
}

// A blank query returns the original array so the Repeater keeps its delegates.
function filter(tips, query) {
    var list = Array.isArray(tips) ? tips : [];
    var words = terms(query);
    if (!words.length) return list;
    return list.filter(function (tip) { return matches(tip, words); });
}
