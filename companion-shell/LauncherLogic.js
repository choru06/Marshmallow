.pragma library

// Index once when installed applications change; typing only filters these records.
function normalized(value) {
    return String(value || "").normalize("NFKC").toLocaleLowerCase().trim();
}

// Hangul is decomposed by Unicode arithmetic alone (no tables from a library).
// NFKC turns compatibility jamo (ㄱ, ㅏ) into conjoining jamo (U+1100…), so
// both a typed "ㅋ" and a decomposed (NFD) name reach the same code points.
var HANGUL_FIRST = 0xAC00, HANGUL_LAST = 0xD7A3;
var LEADING_FIRST = 0x1100, VOWEL_FIRST = 0x1161, TRAILING_FIRST = 0x11A8;
// The keys of the 2-beolsik layout, in Unicode's jamo order.
var LEADING_KEYS = ["r", "R", "s", "e", "E", "f", "a", "q", "Q", "t", "T", "d", "w", "W", "c", "z", "x", "v", "g"];
var VOWEL_KEYS = ["k", "o", "i", "O", "j", "p", "u", "P", "h", "hk", "ho", "hl", "y", "n", "nj", "np", "nl", "b", "m", "ml", "l"];
var TRAILING_KEYS = ["r", "R", "rt", "s", "sw", "sg", "e", "f", "fr", "fa", "fq", "ft", "fx", "fv", "fg", "a", "q", "qt", "t", "T", "d", "w", "c", "z", "x", "v", "g"];

// The leading consonant (초성) of each Hangul syllable, ignoring everything else:
// "시스템 설정" → "ᄉᄉᄐᄉᄌ".
function initials(text) {
    let result = "";
    for (const character of String(text || "")) {
        const code = character.codePointAt(0);
        if (code >= HANGUL_FIRST && code <= HANGUL_LAST)
            result += String.fromCharCode(LEADING_FIRST + Math.floor((code - HANGUL_FIRST) / 588));
        else if (code >= LEADING_FIRST && code < LEADING_FIRST + LEADING_KEYS.length)
            result += character;
    }
    return result;
}

// True for a query made only of leading consonants, such as "ㅋㅋㅇ" or "ㅅ ㅈ".
function isInitialsQuery(query) {
    const compact = normalized(query).replace(/\s+/g, "");
    return compact !== "" && initials(compact) === compact;
}

// The QWERTY keys that produced Hangul typed with the Korean input method left
// on: "ㄹㅑㄱㄷ래ㅌ" or "략ㄷ랱" → "firefox", "ㅊㅐㅇㄷ" → "code". Other characters
// are kept. Returns "" when the text contains no Hangul at all.
function keyboardText(text) {
    let result = "", hangul = false;
    for (const character of String(text || "").normalize("NFKC")) {
        const code = character.codePointAt(0);
        if (code >= HANGUL_FIRST && code <= HANGUL_LAST) {
            const offset = code - HANGUL_FIRST;
            const trailing = offset % 28;
            result += LEADING_KEYS[Math.floor(offset / 588)] + VOWEL_KEYS[Math.floor((offset % 588) / 28)]
                + (trailing ? TRAILING_KEYS[trailing - 1] : "");
            hangul = true;
        } else if (code >= LEADING_FIRST && code < LEADING_FIRST + LEADING_KEYS.length) {
            result += LEADING_KEYS[code - LEADING_FIRST];
            hangul = true;
        } else if (code >= VOWEL_FIRST && code < VOWEL_FIRST + VOWEL_KEYS.length) {
            result += VOWEL_KEYS[code - VOWEL_FIRST];
            hangul = true;
        } else if (code >= TRAILING_FIRST && code < TRAILING_FIRST + TRAILING_KEYS.length) {
            result += TRAILING_KEYS[code - TRAILING_FIRST];
            hangul = true;
        } else result += character;
    }
    return hangul ? result.toLocaleLowerCase().trim() : "";
}

function buildIndex(applications) {
    const seen = Object.create(null);
    const records = [];
    for (const entry of applications) {
        if (!entry || entry.noDisplay || !entry.id || seen[entry.id]) continue;
        seen[entry.id] = true;
        const name = normalized(entry.name || entry.id);
        const search = normalized([entry.name, entry.genericName, entry.id]
            .concat(Array.from(entry.keywords || [])).join(" "));
        records.push({
            entry: entry,
            name: name,
            // Word starts: "visual studio code" is found by "code", "kde-connect" by "connect".
            words: " " + name.replace(/[\s\-_.·]+/g, " "),
            search: search,
            nameInitials: initials(name),
            searchInitials: initials(search),
            categories: Array.from(entry.categories || [])
        });
    }
    return records.sort((a, b) => a.name.localeCompare(b.name)
        || String(a.entry.id).localeCompare(String(b.entry.id)));
}

// How well a record matches, best first: 0 exact name, 1 name prefix, 2 a word
// of the name starts with the query, 3 substring of the name or keywords,
// 4 초성 (leading consonants) of the name, 5 초성 of its keywords, and 6–9 the
// same four text tiers for Latin typed with the Korean input method left on.
// Each tier keeps the index's stable alphabetical order.
function textTier(record, query, words) {
    if (record.name === query) return 0;
    if (record.name.startsWith(query)) return 1;
    if (!words.every(word => record.search.includes(word))) return -1;
    if (record.words.includes(" " + query)) return 2;
    return 3;
}

function tierOf(record, query, words, initialsQuery, keys, keyWords) {
    if (!query) return 3;
    const direct = textTier(record, query, words);
    if (direct >= 0) return direct;
    if (initialsQuery) {
        // One consonant only starts a name; two or more can sit anywhere in it.
        if (initialsQuery.length === 1 ? record.nameInitials.startsWith(initialsQuery)
                : record.nameInitials.includes(initialsQuery)) return 4;
        if (initialsQuery.length > 1 && record.searchInitials.includes(initialsQuery)) return 5;
    }
    // Two keys at least, and a short guess must start a name or a word:
    // a stray "ㅊ" must not list every app with a "c" in it.
    if (keys.length >= 2) {
        const keyed = textTier(record, keys, keyWords);
        if (keyed >= 0 && (keyed <= 2 || keys.length >= 3)) return 6 + keyed;
    }
    return -1;
}

// [{entry, tier}] for every match, best tier first.
function ranked(index, text, category) {
    const query = normalized(text);
    const words = query.split(/\s+/).filter(Boolean);
    const initialsQuery = isInitialsQuery(query) ? query.replace(/\s+/g, "") : "";
    const keys = query && !initialsQuery ? keyboardText(text) : "";
    const keyWords = keys.split(/\s+/).filter(Boolean);
    const groups = Array.from({length: 10}, () => []);
    for (const record of index) {
        if (category && !record.categories.includes(category)) continue;
        const tier = tierOf(record, query, words, initialsQuery, keys, keyWords);
        if (tier >= 0) groups[tier].push({entry: record.entry, tier: tier});
    }
    return [].concat.apply([], groups);
}

function matches(index, text, category) {
    return ranked(index, text, category).map(result => result.entry);
}

// A bounded arithmetic grammar. No expression is ever passed to eval/Function.
function calculate(text) {
    const input = String(text || "").trim().replace(/×/g, "*").replace(/÷/g, "/").replace(/−/g, "-");
    if (input.length < 3 || input.length > 60 || !/[+\-*/%^]/.test(input)) return "";
    // Dates (2026-12-03, 2026.12.03, 12/03/2026) and phone numbers
    // (010-1234-5678) are searched for, not subtracted.
    if (/^\d{4}\s*[-./]\s*\d{1,2}\s*[-./]\s*\d{1,2}\.?$/.test(input) || /^\d{1,2}[-./]\d{1,2}[-./]\d{4}$/.test(input)
        || /^0\d{1,2}-\d{3,4}-\d{4}$/.test(input) || /^\+\d{1,3}-\d{1,4}-\d{3,4}-\d{4}$/.test(input)) return "";
    const tokens = [];
    let offset = 0;
    while (offset < input.length) {
        const rest = input.slice(offset);
        const space = /^\s+/.exec(rest);
        if (space) { offset += space[0].length; continue; }
        const number = /^(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d*)?|\.\d+)/.exec(rest);
        if (number) {
            tokens.push(Number(number[0].replace(/,/g, "")));
            offset += number[0].length;
            continue;
        }
        const operator = /^(?:\*\*|[+\-*/%^()])/.exec(rest);
        if (!operator) return "";
        tokens.push(operator[0]);
        offset += operator[0].length;
    }
    let at = 0;
    function primary() {
        const token = tokens[at++];
        if (typeof token === "number") return token;
        if (token !== "(") throw new Error("Expected a number");
        const value = sum();
        if (tokens[at++] !== ")") throw new Error("Unclosed parenthesis");
        return value;
    }
    function power() {
        const base = primary();
        if (tokens[at] !== "^" && tokens[at] !== "**") return base;
        at++;
        return Math.pow(base, unary());
    }
    function unary() {
        if (tokens[at] === "+") { at++; return unary(); }
        if (tokens[at] === "-") { at++; return -unary(); }
        return power();
    }
    function product() {
        let value = unary();
        while (["*", "/", "%"].includes(tokens[at])) {
            const operation = tokens[at++];
            const right = unary();
            value = operation === "*" ? value * right : operation === "/" ? value / right : value % right;
        }
        return value;
    }
    function sum() {
        let value = product();
        while (tokens[at] === "+" || tokens[at] === "-") {
            const operation = tokens[at++];
            const right = product();
            value = operation === "+" ? value + right : value - right;
        }
        return value;
    }
    try {
        const value = sum();
        if (at !== tokens.length || !Number.isFinite(value)) return "";
        if (Number.isInteger(value)) return String(value);
        // Remove floating-point noise such as 0.1 + 0.2, without rounding away
        // meaningful integer/fraction digits or multiplying large answers to Infinity.
        const rounded = Number(value.toPrecision(15));
        return String(Math.abs(value - rounded) <= Number.EPSILON * Math.abs(value) ? rounded : value);
    } catch (_) {
        return "";
    }
}
