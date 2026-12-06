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
    let base = -1, last = -1, regionalRun = 0, inWord = false, clusterHasText = false;
    // Iterate directly: live counting need not allocate a code-point array.
    for (const ch of text) {
        const cp = ch.codePointAt(0);
        const whitespace = /\s/.test(ch);
        if (!whitespace && !inWord) words++;
        inWord = !whitespace;
        if (last < 0) lines = 1;
        if (cp === 0x0D || (cp === 0x0A && last !== 0x0D)) lines++;
        bytes += cp < 0x80 ? 1 : cp < 0x800 ? 2 : cp < 0x10000 ? 3 : 4;
        let joins = false;
        if (last < 0) joins = false;
        else if (last === 0x0D && cp === 0x0A) joins = true;
        else if (isControl(last) || isControl(cp)) joins = false;
        else if (isExtend(cp) || cp === 0x200D) joins = true;
        else if (last === 0x200D) joins = true;
        else if (isRegional(cp) && isRegional(base) && regionalRun % 2 === 1) joins = true;
        else if (isLeadJamo(base) && (isLeadJamo(cp) || isVowelJamo(cp) || isSyllable(cp))) joins = true;
        else if ((isVowelJamo(base) || isLvSyllable(base)) && (isVowelJamo(cp) || isTailJamo(cp))) joins = true;
        else if ((isTailJamo(base) || isSyllable(base)) && isTailJamo(cp)) joins = true;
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
        if (!isExtend(cp) && cp !== 0x200D) {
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
