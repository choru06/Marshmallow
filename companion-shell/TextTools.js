.pragma library
// SPDX-License-Identifier: MIT
// Pure text statistics for the everyday tools. Characters are counted as
// user-perceived graphemes (Hangul syllables, jamo sequences, emoji ZWJ
// sequences, flags and combining marks stay one character).

function isExtend(cp) {
    return (cp >= 0x0300 && cp <= 0x036F) || (cp >= 0x1AB0 && cp <= 0x1AFF)
        || (cp >= 0x1DC0 && cp <= 0x1DFF) || (cp >= 0x20D0 && cp <= 0x20FF)
        || (cp >= 0xFE00 && cp <= 0xFE0F) || (cp >= 0xFE20 && cp <= 0xFE2F)
        || (cp >= 0x1F3FB && cp <= 0x1F3FF) || (cp >= 0xE0020 && cp <= 0xE007F)
        || (cp >= 0xE0100 && cp <= 0xE01EF) || cp === 0x200C;
}
function isRegional(cp) { return cp >= 0x1F1E6 && cp <= 0x1F1FF; }
function isLeadJamo(cp) { return (cp >= 0x1100 && cp <= 0x115F) || (cp >= 0xA960 && cp <= 0xA97F); }
function isVowelJamo(cp) { return (cp >= 0x1160 && cp <= 0x11A7) || (cp >= 0xD7B0 && cp <= 0xD7C6); }
function isTailJamo(cp) { return (cp >= 0x11A8 && cp <= 0x11FF) || (cp >= 0xD7CB && cp <= 0xD7FB); }
function isSyllable(cp) { return cp >= 0xAC00 && cp <= 0xD7A3; }
function isLvSyllable(cp) { return isSyllable(cp) && (cp - 0xAC00) % 28 === 0; }

// Unicode 16.0 Extended_Pictographic ranges (inclusive), coalesced from
// the Unicode property in Node's Unicode 16.0 data. UAX #29 GB11 requires
// this property on both sides of the ZWJ. QML needs no property escapes.
// https://www.unicode.org/Public/16.0.0/ucd/emoji/emoji-data.txt
var pictographicRanges = [
    0xA9, 0xA9, 0xAE, 0xAE, 0x203C, 0x203C, 0x2049, 0x2049,
    0x2122, 0x2122, 0x2139, 0x2139, 0x2194, 0x2199, 0x21A9, 0x21AA,
    0x231A, 0x231B, 0x2328, 0x2328, 0x2388, 0x2388, 0x23CF, 0x23CF,
    0x23E9, 0x23F3, 0x23F8, 0x23FA, 0x24C2, 0x24C2, 0x25AA, 0x25AB,
    0x25B6, 0x25B6, 0x25C0, 0x25C0, 0x25FB, 0x25FE, 0x2600, 0x2605,
    0x2607, 0x2612, 0x2614, 0x2685, 0x2690, 0x2705, 0x2708, 0x2712,
    0x2714, 0x2714, 0x2716, 0x2716, 0x271D, 0x271D, 0x2721, 0x2721,
    0x2728, 0x2728, 0x2733, 0x2734, 0x2744, 0x2744, 0x2747, 0x2747,
    0x274C, 0x274C, 0x274E, 0x274E, 0x2753, 0x2755, 0x2757, 0x2757,
    0x2763, 0x2767, 0x2795, 0x2797, 0x27A1, 0x27A1, 0x27B0, 0x27B0,
    0x27BF, 0x27BF, 0x2934, 0x2935, 0x2B05, 0x2B07, 0x2B1B, 0x2B1C,
    0x2B50, 0x2B50, 0x2B55, 0x2B55, 0x3030, 0x3030, 0x303D, 0x303D,
    0x3297, 0x3297, 0x3299, 0x3299, 0x1F000, 0x1F0FF, 0x1F10D, 0x1F10F,
    0x1F12F, 0x1F12F, 0x1F16C, 0x1F171, 0x1F17E, 0x1F17F, 0x1F18E, 0x1F18E,
    0x1F191, 0x1F19A, 0x1F1AD, 0x1F1E5, 0x1F201, 0x1F20F, 0x1F21A, 0x1F21A,
    0x1F22F, 0x1F22F, 0x1F232, 0x1F23A, 0x1F23C, 0x1F23F, 0x1F249, 0x1F3FA,
    0x1F400, 0x1F53D, 0x1F546, 0x1F64F, 0x1F680, 0x1F6FF, 0x1F774, 0x1F77F,
    0x1F7D5, 0x1F7FF, 0x1F80C, 0x1F80F, 0x1F848, 0x1F84F, 0x1F85A, 0x1F85F,
    0x1F888, 0x1F88F, 0x1F8AE, 0x1F8FF, 0x1F90C, 0x1F93A, 0x1F93C, 0x1F945,
    0x1F947, 0x1FAFF, 0x1FC00, 0x1FFFD,
];
function isPictographic(cp) {
    if (cp < 0xA9 || cp > 0x1FFFD) return false;
    let low = 0, high = pictographicRanges.length / 2 - 1;
    while (low <= high) {
        const mid = (low + high) >> 1;
        if (cp < pictographicRanges[mid * 2]) high = mid - 1;
        else if (cp > pictographicRanges[mid * 2 + 1]) low = mid + 1;
        else return true;
    }
    return false;
}

// Control boundaries take precedence over combining marks and ZWJ. CRLF
// is the one paired control sequence; other controls are separate clusters.
function isControl(cp) {
    return (cp >= 0 && cp <= 0x1F) || (cp >= 0x7F && cp <= 0x9F)
        || cp === 0x2028 || cp === 0x2029;
}

// ASCII has no combining marks, jamo or emoji. CRLF is its only
// multi-code-unit cluster. Count directly without allocating code-point
// strings or classifying each character with the Unicode rules below.
function scanAscii(text) {
    let characters = text.length, nonSpace = 0, words = 0;
    let lines = text.length ? 1 : 0, last = -1, inWord = false;
    for (let i = 0; i < text.length; ++i) {
        const cp = text.charCodeAt(i);
        // Exactly the ASCII subset of ECMAScript \s, including VT and FF.
        const whitespace = cp === 32 || (cp >= 9 && cp <= 13);
        if (!whitespace) {
            nonSpace++;
            if (!inWord) words++;
        }
        inWord = !whitespace;
        if (cp === 10 && last === 13) characters--;
        else if (cp === 13 || cp === 10) lines++;
        last = cp;
    }
    return {characters, nonSpace, words, lines, bytes: text.length};
}

// Simplified UAX #29 extended grapheme clusters, enough for Korean, emoji
// and combining marks without depending on Intl.Segmenter in QML's engine.
function scan(text) {
    text = String(text);
    if (!/[^\x00-\x7F]/.test(text)) return scanAscii(text);
    let characters = 0, nonSpace = 0, words = 0, lines = 0, bytes = 0;
    let base = -1, zwjBase = -1, last = -1, regionalRun = 0, inWord = false, clusterHasText = false;
    // Iterate directly: live counting need not allocate a code-point array.
    for (const ch of text) {
        const cp = ch.codePointAt(0);
        const whitespace = /\s/.test(ch);
        if (!whitespace && !inWord) words++;
        inWord = !whitespace;
        if (last < 0) lines = 1;
        if (cp === 0x0D || (cp === 0x0A && last !== 0x0D)) lines++;
        bytes += cp < 0x80 ? 1 : cp < 0x800 ? 2 : cp < 0x10000 ? 3 : 4;
        const extend = isExtend(cp);
        let joins = false;
        if (last < 0) joins = false;
        else if (last === 0x0D && cp === 0x0A) joins = true;
        else if (isControl(last) || isControl(cp)) joins = false;
        else if (extend || cp === 0x200D) joins = true;
        else if (last === 0x200D && isPictographic(zwjBase) && isPictographic(cp)) joins = true;
        else if (isRegional(cp) && isRegional(last) && regionalRun % 2 === 1) joins = true;
        else if (isLeadJamo(last) && (isLeadJamo(cp) || isVowelJamo(cp) || isSyllable(cp))) joins = true;
        else if ((isVowelJamo(last) || isLvSyllable(last)) && (isVowelJamo(cp) || isTailJamo(cp))) joins = true;
        else if ((isTailJamo(last) || isSyllable(last)) && isTailJamo(cp)) joins = true;
        if (!joins) {
            characters++;
            regionalRun = 0;
            base = -1;
            clusterHasText = false;
        }
        // Exclude only clusters consisting entirely of whitespace. Removing
        // spaces first can join unrelated regional indicators or Hangul jamo.
        if (!whitespace && !clusterHasText) {
            nonSpace++;
            clusterHasText = true;
        }
        // Keep the last non-Extend only for GB11. A second ZWJ must not
        // inherit an earlier pictograph; Hangul and flags require adjacency.
        if (!extend) {
            if (cp === 0x200D) zwjBase = base;
            base = cp;
            if (isRegional(cp)) regionalRun++;
        }
        last = cp;
    }
    return {characters, nonSpace, words, lines, bytes};
}

function graphemes(text) { return scan(String(text)).characters; }

function utf8Bytes(text) {
    let bytes = 0;
    for (const ch of String(text)) {
        const cp = ch.codePointAt(0);
        bytes += cp < 0x80 ? 1 : cp < 0x800 ? 2 : cp < 0x10000 ? 3 : 4;
    }
    return bytes;
}

function count(text) {
    const value = text === null || text === undefined ? "" : String(text);
    return scan(value);
}

// Explicit, bounded transformations. Null denotes an unsupported operation
// or a size limit; an empty string is a valid result. No external I/O.
var transformLimit = 100000;
function transform(text, operation) {
    if (typeof text !== "string" || text.length > transformLimit) return null;
    let result;
    switch (operation) {
    case "upper": result = text.toUpperCase(); break;
    case "lower": result = text.toLowerCase(); break;
    case "nfc": result = text.normalize("NFC"); break;
    case "lf": result = text.replace(/\r\n|\r/g, "\n"); break;
    case "trim-lines":
    case "remove-empty":
    case "unique-lines":
    case "sort-lines": {
        const normalized = text.replace(/\r\n|\r/g, "\n");
        if (!normalized) return "";
        const trailing = normalized.endsWith("\n");
        let lines = normalized.split("\n");
        if (trailing) lines.pop();
        if (operation === "trim-lines") lines = lines.map(line => line.trim());
        else if (operation === "remove-empty") lines = lines.filter(line => line.trim() !== "");
        else if (operation === "unique-lines") lines = Array.from(new Set(lines));
        else lines.sort();
        result = lines.length ? lines.join("\n") + (trailing ? "\n" : "") : "";
        break;
    }
    default: return null;
    }
    return result.length <= transformLimit ? result : null;
}
function previewText(text) {
    // Bound vertical extent as well as text length, including CRLF and CR.
    let end = Math.min(text.length, 2000);
    const breaks = /\r\n|\r|\n/g;
    let match, count = 0;
    while ((match = breaks.exec(text)) !== null && match.index < end) {
        if (++count === 20) { end = Math.min(end, breaks.lastIndex); break; }
    }
    // Do not cut between surrogate code units or in the middle of CRLF.
    const last = text.charCodeAt(end - 1), next = text.charCodeAt(end);
    if ((last >= 0xD800 && last <= 0xDBFF && next >= 0xDC00 && next <= 0xDFFF)
            || (last === 13 && next === 10)) end--;
    return text.slice(0, end);
}
