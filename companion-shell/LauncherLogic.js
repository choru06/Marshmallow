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
    const source = String(text || "");
    // Most application metadata has no modern Hangul. Skip the JS loop
    // when none of the code points that contribute initials are present.
    if (!/[\u1100-\u1112\uac00-\ud7a3]/.test(source)) return "";
    let result = "";
    for (const character of source) {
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
    const source = String(text || "").normalize("NFKC");
    // Test after normalization: compatibility jamo and enclosed Hangul
    // can become modern syllables or jamo even if the input has none.
    if (!/[\u1100-\u1112\u1161-\u1175\u11a8-\u11c2\uac00-\ud7a3]/.test(source)) return "";
    let result = "", hangul = false;
    for (const character of source) {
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

/* Adapted from Fuzzysort v4.0.2 lowerInfoRemapped bitflags.
 * https://github.com/farzher/fuzzysort/blob/ac4d42ec894a2125d78802ec9b5e74e43518d0fc/fuzzysort.js
 * Use only ASCII lowercase letters in existing normalized text. Exact
 * substring checks remain authoritative; non-ASCII is never rejected here.
 * MIT License
 *
 * Copyright (c) 2018 Stephen Kamenar
 *
 * Permission is hereby granted, free of charge, to any person obtaining a copy
 * of this software and associated documentation files (the "Software"), to deal
 * in the Software without restriction, including without limitation the rights
 * to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
 * copies of the Software, and to permit persons to whom the Software is
 * furnished to do so, subject to the following conditions:
 *
 * The above copyright notice and this permission notice shall be included in all
 * copies or substantial portions of the Software.
 *
 * THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
 * IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
 * FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
 * AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
 * LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
 * OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
 * SOFTWARE.
 */
function searchLetterMask(text) {
    let mask = 0;
    for (let i = 0; i < text.length; ++i) {
        const code = text.charCodeAt(i);
        if (code >= 97 && code <= 122) mask |= 1 << (code - 97);
    }
    return mask;
}

function buildIndex(applications, recoverNames = true, previous = null, next = null) {
    const seen = Object.create(null);
    const records = [];
    for (const entry of applications) {
        if (!entry || entry.noDisplay || !entry.id || seen[entry.id]) continue;
        seen[entry.id] = true;
        const name = normalized(entry.name || entry.id);
        const search = normalized([entry.name, entry.genericName, entry.id]
            .concat(Array.from(entry.keywords || [])).join(" "));
        const cached = previous && previous.get(entry.id);
        if (cached && cached.name === name && cached.search === search) {
            // Keep the current QObject and category observation; derived
            // strings/arrays are immutable and depend only on these inputs.
            const record = Object.assign({}, cached, {
                entry: entry, categories: Array.from(entry.categories || [])
            });
            records.push(record);
            next.set(entry.id, record);
            continue;
        }
        const nameWords = recoverNames ? name.split(/[\s\-_.·]+/).filter(Boolean) : [];
        const record = {
            entry: entry,
            name: name,
            compactName: nameWords.join(""),
            acronym: nameWords.length >= 3 && nameWords.length <= 8
                && nameWords.every(word => /^[a-z][a-z0-9]*$/.test(word))
                ? nameWords.map(word => word[0]).join("") : "",
            // Word starts: "visual studio code" is found by "code", "kde-connect" by "connect".
            words: " " + name.replace(/[\s\-_.·]+/g, " "),
            keyboardName: recoverNames ? keyboardText(name).replace(/[\s\-_.·]+/g, " ") : "",
            latinWords: recoverNames ? name.split(/[^a-z]+/).filter(word => word.length >= 4 && word.length <= 33) : [],
            koreanName: recoverNames ? koreanSpelling(nameWords.join("")) : "",
            koreanWords: nameWords.map(koreanSpelling).filter(Boolean),
            search: search,
            searchMask: applications.length >= 256 ? searchLetterMask(search) : undefined,
            nameInitials: initials(name),
            searchInitials: initials(search),
            categories: Array.from(entry.categories || [])
        };
        records.push(record);
        if (next) next.set(entry.id, record);
    }
    return records.sort((a, b) => a.name.localeCompare(b.name)
        || String(a.entry.id).localeCompare(String(b.entry.id)));
}

// One current-generation index map per engine. Reuse normalized metadata
// derivatives; never carry the old entry or categories into a new record.
// Stay on the original path for small or exceptionally large catalogues.
function createIndexBuilder() {
    let previous = null;
    return function(applications) {
        const bounded = applications.length >= 256 && applications.length <= 4096;
        const next = bounded ? new Map() : null;
        const result = buildIndex(applications, true, bounded ? previous : null, next);
        previous = next;
        return result;
    };
}

// How well a record matches, best first: 0 exact name, 1 name prefix, 2 a word
// of the name starts with the query, 3 substring of the name or keywords,
// 4 초성 (leading consonants) of the name, 5 초성 of its keywords, and 6–9 the
// same four text tiers for Latin typed with the Korean input method left on.
// Each tier keeps the index's stable alphabetical order, except application
// name-only matches precede metadata-only matches within the substring tiers.
function textTier(record, query, words, mask = 0) {
    if (record.name === query) return 0;
    if (record.name.startsWith(query)) return 1;
    // Name tiers above remain independent of the metadata mask.
    if (mask && record.searchMask !== undefined && (record.searchMask & mask) !== mask) return -1;
    if (!words.every(word => record.search.includes(word))) return -1;
    if (record.words.includes(" " + query)) return 2;
    return 3;
}

function tierOf(record, query, words, initialsQuery, keys, keyWords, mask = 0, keyMask = 0) {
    if (!query) return 3;
    const direct = textTier(record, query, words, mask);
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
        const keyed = textTier(record, keys, keyWords, keyMask);
        if (keyed >= 0 && (keyed <= 2 || keys.length >= 3)) return 6 + keyed;
    }
    return -1;
}

// One adjacent swap, insertion, deletion or substitution. Four-letter queries
// allow only swaps: short near-matches are otherwise too ambiguous.
function oneTypo(query, word) {
    const delta = word.length - query.length;
    if (Math.abs(delta) > 1) return false;
    let at = 0;
    while (at < Math.min(query.length, word.length) && query[at] === word[at]) at++;
    if (delta === 0) {
        if (at === query.length) return false;
        if (query[at] === word[at + 1] && query[at + 1] === word[at]
                && query.slice(at + 2) === word.slice(at + 2)) return true;
        return query.length >= 5 && query.slice(at + 1) === word.slice(at + 1);
    }
    if (query.length < 5) return false;
    return delta === 1 ? query.slice(at) === word.slice(at + 1)
        : query.slice(at + 1) === word.slice(at);
}

// Compare decomposed Hangul jamo, not whole syllables: a single vowel or
// final-consonant mistake can change an entire displayed syllable. Require
// three syllables to avoid guessing very short names; bound input and index.
function koreanSpelling(text) {
    return /^[가-힣]{3,32}$/.test(text) ? text.normalize("NFD") : "";
}

function recoverKoreanApps(index, query, category) {
    if (!/^[가-힣]+(?:\s+[가-힣]+)*$/.test(query)) return [];
    const spelling = koreanSpelling(query.replace(/\s+/g, ""));
    if (!spelling) return [];
    const whole = [], words = [];
    for (const record of index) {
        if (category && !record.categories.includes(category)) continue;
        if (record.koreanName && oneTypo(spelling, record.koreanName)) {
            whole.push({entry: record.entry, tier: 18});
            if (whole.length === 5) break;
        } else if (words.length < 5 && record.koreanWords.some(word => oneTypo(spelling, word)))
            words.push({entry: record.entry, tier: 19});
    }
    return whole.concat(words).slice(0, 5);
}

// Only when regular search found nothing: recover a Korean name typed in the
// Latin layout, then a single typo in a Latin name. Never guess from keywords
// or IDs; keep the displayed names, category filter and stable order.
function recoverApps(index, query, category) {
    const compact = query.replace(/\s+/g, " ");
    if (compact.length > 64 || !/^[a-z]+(?: [a-z]+)*$/.test(compact)
            || compact.replace(/ /g, "").length < 3) return [];
    const layout = [[], [], []], typos = [[], []];
    const typoQuery = /^[a-z]{4,32}$/.test(compact);
    let hasLayout = false;
    for (const record of index) {
        if (category && !record.categories.includes(category)) continue;
        const keys = record.keyboardName;
        const tier = !keys ? -1 : keys === compact ? 0 : keys.startsWith(compact) ? 1
            : (" " + keys).includes(" " + compact) ? 2 : -1;
        if (tier >= 0) {
            hasLayout = true;
            if (layout[tier].length < 5) layout[tier].push({entry: record.entry, tier: 10 + tier});
            if (layout[0].length === 5) break;
        }
        // Layout matches always win over typos. Until one exists, retain only
        // the first five candidates per typo tier in stable index order.
        if (typoQuery && !hasLayout) {
            const exactName = record.name === record.latinWords[0] && record.latinWords.length === 1;
            const group = typos[exactName ? 0 : 1];
            if (group.length < 5 && record.latinWords.some(word => oneTypo(compact, word)))
                group.push({entry: record.entry, tier: exactName ? 13 : 14});
        }
    }
    const layoutMatches = [].concat.apply([], layout);
    return (layoutMatches.length ? layoutMatches : [].concat.apply([], typos)).slice(0, 5);
}

// Match a contiguous Korean name fragment with complete syllables and leading
// consonants mixed together. A consonant stands for exactly one syllable.
// Compile each leading consonant into its contiguous 588-syllable range.
// Every token still consumes exactly one UTF-16 code unit, as before.
function mixedNamePattern(query) {
    let pattern = "";
    for (let at = 0; at < query.length; at++) {
        const character = query[at];
        const code = query.charCodeAt(at);
        if (code >= LEADING_FIRST && code < LEADING_FIRST + LEADING_KEYS.length) {
            const first = HANGUL_FIRST + (code - LEADING_FIRST) * 588;
            pattern += "[" + character + String.fromCharCode(first) + "-" + String.fromCharCode(first + 587) + "]";
        } else pattern += character.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    }
    return new RegExp(pattern);
}

function mixedNameTier(name, query, pattern = mixedNamePattern(query)) {
    const start = name.search(pattern);
    return start < 0 ? -1 : start === 0 ? (name.length === query.length ? 0 : 1) : 2;
}

// Recover only from displayed app names, never keywords, IDs, arbitrary paths
// or commands. Keep exact compact names above prefixes and other name forms.
function recoverNameForms(index, query, category) {
    const compact = query.replace(/[\s\-_.·]+/g, "");
    if (compact.length < 3 || compact.length > 64
            || !/^[a-z0-9가-힣\u1100-\u1112]+$/.test(compact) || !/[a-z가-힣]/.test(compact))
        return [];
    const mixed = /^[가-힣\u1100-\u1112]+$/.test(compact) && /[\u1100-\u1112]/.test(compact);
    const pattern = mixed ? mixedNamePattern(compact) : null;
    const groups = [[], [], []];
    const acronymQuery = /^[a-z]{3,8}$/.test(query);
    for (const record of index) {
        if (category && !record.categories.includes(category)) continue;
        let tier = -1;
        if (mixed) tier = mixedNameTier(record.compactName, compact, pattern);
        else if (record.compactName === compact) tier = 0;
        else if (record.compactName.startsWith(compact)) tier = 1;
        else if (acronymQuery && record.acronym === query) tier = 2;
        if (tier >= 0 && groups[tier].length < 5) {
            groups[tier].push({entry: record.entry, tier: 15 + tier});
            if (groups[0].length === 5) break;
        }
    }
    return [].concat.apply([], groups).slice(0, 5);
}

// [{entry, tier}] for every match, best tier first. The optional recovery is
// for application names only, not settings suggestions or shell commands.
function ranked(index, text, category, recover = true, scan = null) {
    const query = normalized(text);
    const words = query.split(/\s+/).filter(Boolean);
    const initialsQuery = isInitialsQuery(query) ? query.replace(/\s+/g, "") : "";
    const keys = query && !initialsQuery ? keyboardText(text) : "";
    const keyWords = keys.split(/\s+/).filter(Boolean);
    const mask = searchLetterMask(query), keyMask = searchLetterMask(keys);
    const groups = Array.from({length: 10}, () => []);
    const directNames = [], keyboardNames = [];
    for (const record of scan ? scan.rows : index) {
        if (category && !record.categories.includes(category)) continue;
        const tier = tierOf(record, query, words, initialsQuery, keys, keyWords, mask, keyMask);
        if (tier < 0) continue;
        if (scan) scan.matched.push(record);
        const result = {entry: record.entry, tier: tier};
        if (recover && query && tier === 3 && words.every(word => record.name.includes(word)))
            directNames.push(result);
        else if (recover && tier === 9 && keyWords.every(word => record.name.includes(word)))
            keyboardNames.push(result);
        else groups[tier].push(result);
    }
    groups[3] = directNames.concat(groups[3]);
    groups[9] = keyboardNames.concat(groups[9]);
    const found = [].concat.apply([], groups);
    if (!recover) return found;
    if (found.length) {
        // A keyword or desktop ID can coincidentally match a name without
        // separators. Do not let metadata-only hits suppress an exact compact
        // displayed name. Direct name matches and weaker guesses keep their
        // existing precedence; settings and command search never use recovery.
        const compact = query.replace(/[\s\-_.·]+/g, "");
        if (!directNames.length && found.every(result => result.tier === 3)
                && /^[a-z0-9가-힣]+$/.test(compact)) {
            const exact = recoverNameForms(index, query, category)
                .filter(result => result.tier === 15)
                .map(result => ({entry: result.entry, tier: 3}));
            if (exact.length) {
                const seen = new Set(exact.map(result => result.entry.id));
                return exact.concat(found.filter(result => !seen.has(result.entry.id)));
            }
        }
        return found;
    }
    const forms = recoverNameForms(index, query, category);
    if (forms.length) return forms;
    const korean = recoverKoreanApps(index, query, category);
    return korean.length ? korean : recoverApps(index, query, category);
}

// Cache only the current catalog's most recent queries. Replacing the index
// creates a new ranker, so removed or renamed apps cannot survive a refresh.
// Results are read-only, like the index itself.
function createRanker(index) {
    const recent = new Map();
    // Only direct literal matches are monotone. Never narrow from final
    // results: typo/name-form/keyboard recovery can introduce new apps.
    let previous = null;
    function lookup(text, category) {
        const key = JSON.stringify([String(text || ""), String(category || "")]);
        if (recent.has(key)) {
            const cached = recent.get(key);
            recent.delete(key);
            recent.set(key, cached);
            return cached;
        }
        const query = normalized(text);
        // A single ASCII word has no initials/key-layout tiers. If it grows
        // by a suffix, exact/prefix and search-substring hits can only shrink.
        // Other queries (including IME composition and multiword edits)
        // always take the full path. Recovery still receives the full index.
        let scan = null;
        if (index.length >= 256 && /^[a-z0-9]+$/.test(query)) {
            let candidates = previous && previous.category === category
                && query.startsWith(previous.query) ? previous.rows : index;
            // Editing/backspacing can branch from a cached prefix rather
            // than the last uncached query. Use the smallest proven superset.
            // Retain only selective scans (16 x 1024 references at most);
            // broad results keep the original single previous observation.
            if (candidates.length > 0) {
                for (const cached of recent.values()) {
                    const prior = cached.prefix;
                    if (prior && prior.category === category
                            && prior.rows.length < candidates.length && query.startsWith(prior.query)) {
                        candidates = prior.rows;
                        if (!candidates.length) break;
                    }
                }
            }
            scan = {rows: candidates, matched: []};
        }
        const result = ranked(index, text, category, true, scan);
        previous = scan ? {query: query, category: category, rows: scan.matched} : null;
        const cached = {result, prefix: previous && previous.rows.length <= 1024 ? previous : null};
        recent.set(key, cached);
        if (recent.size > 16) recent.delete(recent.keys().next().value);
        return cached;
    }
    function rank(text, category) {
        return lookup(text, category).result;
    }
    // The GridView needs the entries, not the score wrappers. Keep both
    // projections in the same bounded cache, only for views actually opened.
    rank.view = function(text, category) {
        const cached = lookup(text, category);
        if (!cached.view) {
            const ranking = cached.result;
            cached.view = {ranking, entries: ranking.map(row => row.entry)};
        }
        return cached.view;
    };
    // History contains exact desktop IDs. A new catalogue owns a new map,
    // and a disabled or empty history never needs one.
    let byId = null;
    rank.recents = function(ids) {
        if (!ids.length) return [];
        if (!byId) {
            byId = new Map();
            for (const row of index) byId.set(row.entry.id, row.entry);
        }
        return ids.map(id => byId.get(id)).filter(Boolean);
    };
    return rank;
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
    // Reject invalid intermediate values before another operation can hide them.
    function finite(value) {
        if (!Number.isFinite(value)) throw new Error("Non-finite result");
        return value;
    }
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
        return finite(Math.pow(base, unary()));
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
            value = finite(operation === "*" ? value * right : operation === "/" ? value / right : value % right);
        }
        return value;
    }
    function sum() {
        let value = product();
        while (tokens[at] === "+" || tokens[at] === "-") {
            const operation = tokens[at++];
            const right = product();
            value = finite(operation === "+" ? value + right : value - right);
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

// Settings search is a navigation-only namespace. A search can never toggle
// a preference, run an arbitrary command or invoke a system module by name.
var wallpaperSetting = {id:"wallpaper", name:"바탕화면", page:"wallpaper", feature:"standalone",
    keywords:["바탕 화면","마시멜로 위치","배경 그림","리본 배경"], hint:"배경 그림 · 마시멜로 위치"};
var settingPages = [
    // Brightness needs a controllable backlight; the other display settings do not.
    {id:"startup-apps", name:"자동 시작 앱", keywords:["자동 시작","시작 프로그램","로그인 앱","로그인 시 실행","startup apps","autostart","login items"], page:"controls", hint:"제어 센터 · 기기 정보 · 자동 시작 앱", feature:"startupApps", focusTarget:"startupAppsToggle"},
    {id:"brightness", name:"화면 밝기", keywords:["밝기","백라이트","brightness","backlight"], page:"controls", hint:"제어 센터 · 화면 밝기", feature:"brightness", focusTarget:"brightnessSlider"},
    {id:"display", name:"화면 설정", keywords:["화면","배율","모니터","해상도","주사율","화면 회전","화면 방향","디스플레이","display","screen","scale","rotation","resolution","refresh rate","orientation"], page:"controls", hint:"제어 센터 · 화면"},
    {id:"sound", name:"소리와 마이크", keywords:["음량","볼륨","음소거","오디오","마이크","volume","audio","sound","microphone"], page:"controls", hint:"제어 센터 · 소리", focusTarget:"volumeSlider"},
    {id:"network", name:"인터넷과 Wi-Fi", keywords:["네트워크","무선","와이파이","wifi","wi-fi","network","internet"], page:"controls", hint:"제어 센터 · 인터넷", focusTarget:"wifiToggle"},
    {id:"network-addresses", name:"네트워크 정보", keywords:["IP 주소","IPv4","IPv6","유선 연결","랜 주소","ip address","ethernet","network details","게이트웨이","기본 게이트웨이","기본 경로","DNS","DNS 서버","default gateway","default route","nameserver","연결 진단","인터넷 연결 검사","connectivity check"], page:"controls", hint:"제어 센터 · 네트워크 정보", focusTarget:"networkInfoToggle"},
    {id:"bluetooth", name:"블루투스", keywords:["블루투스","이어폰","bluetooth"], page:"controls", hint:"제어 센터 · 블루투스", focusTarget:"bluetoothToggle"},
    {id:"appearance", name:"테마와 색상", keywords:["모양","테마","색상","다크 모드","밝은 모드","강조색","theme","color","appearance","dark mode","light mode","accent"], page:"appearance", section:"appearance", hint:"모양 · 테마 공방"},
    {id:"materials", name:"재질과 장식", keywords:["재질","토핑","광택","질감","효과","material","texture","effect"], page:"appearance", section:"appearance", hint:"모양 · 직접 조합"},
    {id:"font", name:"글꼴", keywords:["서체","글자","나눔스퀘어라운드","suit","font","typography"], page:"appearance", section:"appearance", hint:"모양 · 글꼴", focusTarget:"fontSelector"},
    {id:"accessibility", name:"접근성 설정", keywords:["접근성","accessibility"], page:"appearance", section:"behavior", hint:"모양 · 화면 동작"},
    {id:"reach-hand", name:"한 손 조작", keywords:["한 손 조작","한손 모드","한 손 모드","one handed mode","reachability"], page:"appearance", section:"behavior", hint:"접근성 · 화면", focusTarget:"reachHandSelector"},
    {id:"contrast", name:"고대비 모드", keywords:["고대비","high contrast","contrast"], page:"appearance", section:"behavior", hint:"접근성 · 화면", focusTarget:"highContrastToggle"},
    {id:"transparency", name:"투명도 줄이기", keywords:["투명도 줄이기","투명도 감소","reduce transparency"], page:"appearance", section:"behavior", hint:"접근성 · 화면", focusTarget:"reduceTransparencyToggle"},
    {id:"text-size", name:"글자 크기", keywords:["글자 크기","글씨 크기","텍스트 크기","text size","font size"], page:"appearance", section:"appearance", hint:"접근성 · 글꼴", focusTarget:"textScaleSelector"},
    {id:"reduce-motion", name:"움직임 줄이기", keywords:["움직임 줄이기","모션 감소","reduced motion","reduce motion"], page:"appearance", section:"behavior", hint:"접근성 · 화면 동작", focusTarget:"reducedMotionToggle"},
    {id:"edges", name:"화면 모서리", keywords:["둥근","모서리","반경","radius","corner","rounded edges"], page:"appearance", section:"appearance", hint:"모양 · 화면"},
    {id:"graphics", name:"그래픽 품질", keywords:["성능","그래픽","저사양","절전","graphics","performance","quality"], page:"appearance", section:"appearance", hint:"모양 · 화면"},
    {id:"dock", name:"앱 바와 스와이프 제스처", aliases:["독"], keywords:["앱 바","독","제스처","자동 숨기기","dock","gesture","touch","auto hide"], page:"appearance", section:"appearance", hint:"모양 · 화면"},
    {id:"motion", name:"디저트 모션", keywords:["모션","움직임","애니메이션","motion","animation"], page:"motion", hint:"디저트 모션 스튜디오"},
    {id:"widgets", name:"바탕 화면 카드", aliases:["위젯"], keywords:["바탕 화면 위젯","위젯","카드","시계","달력","widget","clock","calendar"], page:"appearance", section:"widgets", hint:"꾸미기 · 바탕 화면 카드"},
    {id:"island", name:"진행 중인 일", aliases:["다이나믹 아일랜드","아일랜드"], keywords:["다이나믹 아일랜드","아일랜드","음악","미디어","자동 접기","island","media","music"], page:"appearance", section:"island", hint:"꾸미기 · 진행 중인 일"},
    {id:"profiles", name:"저장한 꾸밈과 설정 백업", aliases:["프리셋"], keywords:["저장한 꾸밈","프리셋","백업","가져오기","내보내기","복원","preset","profile","backup","restore","import","export"], page:"appearance", section:"profiles", hint:"꾸미기 · 저장한 꾸밈", focusTarget:"backupSection"},
    {id:"weather", name:"날씨와 배경", keywords:["날씨","지역","배경화면","잠금화면","weather","wallpaper","location"], page:"weather", hint:"날씨와 배경"},
    wallpaperSetting,
    {id:"app-lab", name:"앱 아이콘과 앱별 테마", keywords:["실험실","아이콘","앱 꾸미기","app lab","icon","application theme"], page:"app-lab", hint:"앱 꾸미기 실험실"},
    {id:"notifications", name:"알림과 방해 금지", keywords:["알림","방해 금지","방해금지","notifications","dnd","do not disturb"], page:"controls", hint:"제어 센터 · 알림"},
    {id:"do-not-disturb", name:"방해 금지", keywords:["방해 금지","방해금지","알림 끄기","알림 일시 중지","dnd","do not disturb","silence notifications"], page:"controls", hint:"제어 센터 · 방해 금지", feature:"doNotDisturb", focusTarget:"dndToggle"},
    {id:"auto-lock", name:"자동 잠금", keywords:["자동 잠금","화면 잠금","유휴 잠금","잠금 시간","auto lock","automatic lock","screen lock","idle lock"], page:"controls", hint:"제어 센터 · 자동 잠금", feature:"autoLock", focusTarget:"autoLockToggle"},
    {id:"accounts", name:"계정", keywords:["계정","사용자 계정","내 계정","암호 변경","비밀번호 변경","로그인 암호","관리자 계정","사용자 관리","사용자 추가",
        "user accounts","account","change password","users"],
        page:"settings", hint:"설정 · 일반 · 계정", feature:"standalone", focusTarget:"accountsToggle"},
    {id:"keyring", name:"키 저장소", keywords:["키 저장소","키링","암호 보관함","비밀번호 보관","저장된 암호","키 저장소 잠그기","keyring","secret service",
        "gnome keyring","kwallet","password storage"],
        page:"settings", hint:"설정 · 일반 · 키 저장소", feature:"standalone", focusTarget:"keyringToggle"},
    {id:"system-time", name:"날짜와 시간", keywords:["날짜와 시간","날짜 설정","시간 설정","시간대","표준시","자동 시간 동기화","시간 동기화","date and time","time zone","timezone","ntp","time synchronization"], page:"controls", hint:"제어 센터 · 날짜와 시간", feature:"standalone", focusTarget:"systemTimeToggle"},
    {id:"home-storage", name:"저장 공간", keywords:["저장 용량","저장공간","디스크 공간","디스크 용량","남은 용량","storage","disk space","storage capacity","free space"], page:"controls", hint:"제어 센터 · 기기 정보 · 내 파일 저장 공간", focusTarget:"homeStorageRefresh"},
    {id:"external-storage", name:"외부 저장 장치", keywords:["usb","외장 하드","이동식 디스크","usb drive","removable drive","external storage"], page:"controls", hint:"제어 센터 · 기기 정보 · 외부 저장 장치", focusTarget:"externalStorageRefresh"},
    {id:"recent-files", name:"최근 파일", keywords:["최근 문서","최근 사용한 파일","recent files","recent documents"], page:"controls", hint:"제어 센터 · 최근 파일", focusTarget:"recentFilesToggle"},
    {id:"device-info", name:"기기 정보와 문제 해결", keywords:["기기 정보","시스템 정보","문제 해결","device information","system information","troubleshooting"], page:"controls", hint:"제어 센터 · 기기 정보", focusTarget:"deviceInfoToggle"},
    {id:"session-diagnostics", name:"연결 상태 점검", keywords:["시스템 진단","세션 진단","diagnostics","session diagnostics"], page:"controls", hint:"제어 센터 · 기기 정보 · 연결 상태 점검", feature:"standalone", focusTarget:"standaloneDiagnosticsToggle"},
    {id:"default-apps", name:"기본 앱과 연결 프로그램", keywords:["기본 앱","기본 프로그램","연결 프로그램","파일 연결","파일 형식","기본 브라우저",
        "웹 브라우저","이미지 뷰어","사진 뷰어","http","https","jpeg","jpg","png","web browser","image viewer",
        "default apps","default browser","file associations","open with"], page:"controls", hint:"제어 센터 · 기본 앱과 연결 프로그램", feature:"standalone", focusTarget:"defaultAppsToggle"},
    {id:"magnifier", name:"화면 돋보기", keywords:["화면 확대","돋보기","화면 배율 확대","magnifier","magnification","screen zoom"], page:"controls", hint:"제어 센터 · 화면 돋보기", feature:"magnifier", focusTarget:"magnifierToggle"},
    {id:"auto-power", name:"자동 전원 모드", keywords:["자동 전원 모드","배터리 절전","전원 연결","전원 모드","power profile","automatic power mode","battery saver","power policy"], page:"controls", hint:"제어 센터 · 전원 모드", feature:"autoPower", focusTarget:"autoPowerModeToggle"},
    {id:"screen-recording", name:"화면 녹화", keywords:["화면 녹화","스크린 레코딩","동영상 녹화","screen recording","screen recorder"], page:"controls", hint:"제어 센터 · 화면 녹화", feature:"recording", focusTarget:"screenRecordingToggle"},
    {id:"clipboard-history", name:"클립보드 기록", keywords:["클립보드","복사 기록","붙여넣기 기록","clipboard","clipboard history","copy history"], page:"controls", hint:"제어 센터 · 클립보드 기록", feature:"clipboard", focusTarget:"clipboardCurrent"},
    {id:"timer-settings", name:"타이머 설정", keywords:["타이머 설정","집중 타이머","휴식 타이머","timer settings","focus timer","countdown"], page:"controls", hint:"제어 센터 · 타이머", feature:"timer", focusTarget:"timerCurrent"},
    {id:"audio-output", name:"소리 출력", keywords:["소리 출력","출력 장치","스피커 선택","헤드폰 선택","audio output","output device"], page:"controls", hint:"제어 센터 · 소리 출력", feature:"audioOutput", focusTarget:"audioOutputPicker"},
    {id:"audio-input", name:"소리 입력", keywords:["소리 입력","입력 장치","마이크 선택","audio input","input device"], page:"controls", hint:"제어 센터 · 소리 입력", feature:"audioInput", focusTarget:"audioInputPicker"},
    {id:"app-audio", name:"앱별 음량", keywords:["앱별 음량","앱 볼륨","볼륨 믹서","app volume","volume mixer","per app audio"], page:"controls", hint:"제어 센터 · 소리 장치와 앱 음량", feature:"audioDevices", focusTarget:"audioDevicesToggle"},
    {id:"pointer", name:"마우스·터치패드 설정", keywords:["마우스","터치패드","트랙패드","포인터 속도","마우스 감도","탭 클릭","자연스러운 스크롤","mouse","pointer speed","mouse sensitivity","touchpad","trackpad","tap to click","natural scrolling"], page:"settings", hint:"설정 · 기기 · 마우스와 터치패드", feature:"pointerSettings", focusTarget:"pointerSettingsToggle"},
    {id:"file-backup", name:"파일 백업", keywords:["예약 백업","백업 예약","백업 상태","마지막 백업","file backup","scheduled backup","backup schedule"],
        page:"settings", hint:"설정 · 일반 · 파일 백업", feature:"standalone", focusTarget:"fileBackupToggle"},
    {id:"disk-space", name:"저장 장치별 여유 공간", keywords:["디스크별 여유 공간","공간 부족","디스크 부족","디스크별 용량","여유 공간","low disk space","mounted disks"],
        page:"settings", hint:"설정 · 일반 · 저장 장치별 여유 공간", feature:"standalone", focusTarget:"diskSpaceToggle"},
    {id:"disk-health", name:"디스크 상태", keywords:["디스크 건강","저장 장치 상태","디스크 경고","SMART","S.M.A.R.T.","NVMe","SSD 상태","disk health","drive health"],
        page:"settings", hint:"설정 · 일반 · 디스크 상태", feature:"standalone", focusTarget:"diskHealthToggle"},
    {id:"system-updates", name:"시스템 업데이트", keywords:["업데이트","소프트웨어 업데이트","system updates","software updates"], page:"settings", hint:"설정 · 일반 · 시스템 업데이트", feature:"standalone", focusTarget:"systemUpdatesToggle"},
    {id:"input-test", name:"키보드·마우스 테스트", keywords:["키보드 테스트","마우스 테스트","입력 테스트","keyboard test","mouse test","input test"], page:"controls", hint:"제어 센터 · 기기 정보 · 입력 테스트", focusTarget:"inputCheckToggle"},
    {id:"keep-awake", name:"화면 켜 두기", keywords:["화면 켜 두기","화면 꺼짐 방지","절전 방지","keep awake","prevent sleep","keep screen on"], page:"controls", hint:"제어 센터 · 화면 켜 두기", feature:"keepAwake", focusTarget:"keepAwakeCurrent"},
    {id:"capture", name:"화면 캡처", keywords:["캡처","스크린샷","screenshot","capture"], page:"capture", hint:"화면 캡처 · Spectacle 필요", feature:"captureReady"},
    {id:"night-light", name:"야간 모드", keywords:["야간 모드","블루라이트 필터","블루라이트","색 온도","눈 보호","night light","blue light","color temperature"], page:"nightlight", hint:"독립 세션 · 야간 모드", feature:"nightLight"}
];
// System pages are navigation targets, never executable search actions.
var inputSettingModules = ["kcm_keys", "kcm_keyboard", "kcm_mouse", "kcm_touchpad"];
settingPages = settingPages.concat([
    {id:"system-shortcuts", name:"시스템 단축키", keywords:["단축키","전역 단축키","키 조합","shortcut","shortcuts","hotkey","keybinding"], page:"controls", hint:"제어 센터 · 기기 설정 · 시스템 단축키", module:"kcm_keys", focusTarget:"kcm_keys"},
    {id:"keyboard-settings", name:"키보드 설정", keywords:["키보드","키 반복","자판","키보드 배열","입력 언어","keyboard","keyboard layout","key repeat"], page:"controls", hint:"제어 센터 · 기기 설정 · 키보드", module:"kcm_keyboard", focusTarget:"kcm_keyboard"},
    {id:"mouse-settings", name:"마우스 설정", keywords:["마우스","포인터 속도","마우스 감도","왼손잡이","mouse","pointer speed","mouse sensitivity"], page:"controls", hint:"제어 센터 · 기기 설정 · 마우스", module:"kcm_mouse", focusTarget:"kcm_mouse"},
    {id:"touchpad-settings", name:"터치패드 설정", keywords:["터치패드","트랙패드","탭 클릭","자연스러운 스크롤","touchpad","trackpad","tap to click","natural scrolling"], page:"controls", hint:"제어 센터 · 기기 설정 · 터치패드", module:"kcm_touchpad", focusTarget:"kcm_touchpad"}
]);
// Closed navigation catalogs never invoke app-name typo/layout recovery.
var settingIndex = buildIndex(settingPages, false);

// Handle specific wallpaper requests before the broader "배경" weather
// shortcut. A longer phrase such as "바탕 화면 카드" still opens widgets.
function wallpaperNavigation(text, features) {
    if (!settingAllowed(wallpaperSetting, features)) return null;
    const query = normalized(text).replace(/\s+/g, " ");
    return query === wallpaperSetting.name || wallpaperSetting.keywords.includes(query)
        ? wallpaperSetting : null;
}

// Whole aliases give accessibility controls a direct navigation result.
// This is a closed catalog; no setting is written by a search.
function accessibilityNavigation(text) {
    const query = normalized(text);
    return settingPages.find(entry =>
        ["accessibility","contrast","transparency","text-size","reduce-motion","reach-hand"].includes(entry.id)
        && [entry.name].concat(entry.keywords).some(word => normalized(word) === query)) || null;
}

// A quiet-mode search is navigation, never a request to start a focus timer.
// Only offer the direct control when the current session exposes it.
function doNotDisturbNavigation(text, features) {
    const query = normalized(text);
    const entry = settingPages.find(row => row.id === "do-not-disturb");
    return settingAllowed(entry, features)
        && [entry.name].concat(entry.keywords).some(word => normalized(word) === query) ? entry : null;
}

// null means ordinary app search. A colon permits browsing the settings index
// with an empty query; bare "설정" and "Settings" are launcher commands.
function settingQuery(text) {
    const value = normalized(text);
    const match = /^(?:설정|settings)(?:\s*:\s*|\s+)(.*)$/.exec(value);
    return match ? match[1].trim().slice(0, 120) : null;
}
function settingAllowed(entry, features) {
    if (entry.module && (!features || !Array.isArray(features.modules)
            || !inputSettingModules.includes(entry.module) || !features.modules.includes(entry.module))) return false;
    return !entry.feature || !!features && features[entry.feature] === true;
}
function settingMatches(query, features) {
    if (query === null || typeof query !== "string") return [];
    const wanted = normalized(query).slice(0, 120);
    const found = wanted ? ranked(settingIndex, wanted, "", false).map(result => result.entry) : settingPages;
    // This is a finite, trusted catalog, not an unbounded desktop/file index.
    // Explicit navigation mode must make even the last entry discoverable.
    return found.filter(entry => settingAllowed(entry, features));
}

// Settings offered beside ordinary app search. Stricter than the namespace, so
// that typing an app's name does not list every setting containing its letters:
// a whole name or keyword, the start of their words (three Latin letters or two
// other characters at least), two or more 초성 of a name, or the same word
// starts typed with the Korean input method left on.
function prepareSettingSuggestion(query) {
    const initial = isInitialsQuery(query);
    const compact = initial ? query.replace(/\s+/g, "") : "";
    const direct = !initial && query.length >= (/^[\x00-\x7f]*$/.test(query) ? 3 : 2)
        ? query.split(/[\s\-_.·]+/).filter(Boolean) : [];
    let keyWords;
    return {
        query, initial, compact, direct,
        fallbackWords() {
            if (keyWords === undefined) {
                const keys = keyboardText(query);
                keyWords = keys.length >= 3 ? keys.split(/[\s\-_.·]+/).filter(Boolean) : [];
            }
            return keyWords;
        }
    };
}
function suggestsPreparedSetting(entry, plan, tier) {
    const terms = [entry.name].concat(entry.keywords).map(normalized);
    if (terms.includes(plan.query)) return true;
    if (plan.initial) {
        // Former names count like the name, so their 초성 still finds them.
        return plan.compact.length >= 2 && (tier === 4
            || (entry.aliases || []).some(alias => initials(normalized(alias)).includes(plan.compact)));
    }
    let boundaries;
    function starts(words) {
        if (!words.length) return false;
        if (boundaries === undefined)
            boundaries = terms.map(term => " " + term.replace(/[\s\-_.·]+/g, " "));
        return words.every(word => boundaries.some(term => term.includes(" " + word)));
    }
    return starts(plan.direct) || starts(plan.fallbackWords());
}
// Where opening something lands: a page, its section and the control focused
// there. The appearance page without a section is its appearance section.
function destinationKey(page, section, focusTarget) {
    return [page, section || (page === "appearance" ? "appearance" : ""), focusTarget || ""].join("/");
}
// `taken` holds the destination keys already listed above the suggestions; each
// destination is offered only once.
function settingSuggestions(text, features, taken) {
    const query = normalized(text).slice(0, 120);
    if (!query || settingQuery(text) !== null) return [];
    const listed = new Set(Array.from(taken || []));
    const plan = prepareSettingSuggestion(query);
    const matches = [];
    for (const result of ranked(settingIndex, query, "", false)) {
        const entry = result.entry;
        if (!settingAllowed(entry, features)) continue;
        const key = destinationKey(entry.page, entry.section, settingFocusTarget(entry));
        if (listed.has(key) || !suggestsPreparedSetting(entry, plan, result.tier)) continue;
        listed.add(key);
        matches.push(entry);
        if (matches.length === 2) break;
    }
    return matches;
}

// The only controls a settings result may ask the destination page to focus.
var settingFocusTargets = ["displaySettingsHeading", "pointerSettingsToggle", "systemUpdatesToggle", "fileBackupToggle", "diskSpaceToggle", "diskHealthToggle",
    "wifiToggle", "networkInfoToggle", "brightnessSlider", "volumeSlider", "bluetoothToggle",
    "fontSelector", "backupSection", "reachHandSelector", "highContrastToggle", "reduceTransparencyToggle", "textScaleSelector", "reducedMotionToggle", "defaultAppsToggle", "magnifierToggle", "autoPowerModeToggle", "autoLockToggle", "systemTimeToggle", "startupAppsToggle",
    "homeStorageRefresh", "externalStorageRefresh", "recentFilesToggle", "deviceInfoToggle", "standaloneDiagnosticsToggle",
    "screenRecordingToggle", "clipboardCurrent", "timerCurrent", "audioOutputPicker", "audioInputPicker", "audioDevicesToggle", "inputCheckToggle", "keepAwakeCurrent", "dndToggle",
    "accountsToggle", "keyringToggle"];
function settingFocusTarget(entry) {
    if (entry && entry.module && entry.module === entry.focusTarget && inputSettingModules.includes(entry.module))
        return entry.focusTarget;
    return entry && settingFocusTargets.indexOf(entry.focusTarget) >= 0 ? entry.focusTarget : "";
}

// Explicit file-place namespace: only known user directories, never path
// search or arbitrary input passed to an executable.
var filePlaces = [
    {id:"home",name:"홈 폴더",keywords:["홈","home","personal folder"]},
    {id:"downloads",name:"다운로드 폴더",keywords:["다운로드","download","downloads"]},
    {id:"documents",name:"문서 폴더",keywords:["문서","documents","document"]},
    {id:"pictures",name:"사진 폴더",keywords:["사진","이미지","pictures","photos"]},
    {id:"desktop",name:"바탕 화면 폴더",keywords:["바탕 화면","desktop"]},
    {id:"music",name:"음악 폴더",keywords:["음악","music"]},
    {id:"videos",name:"동영상 폴더",keywords:["동영상","비디오","videos","video"]}
];
var filePlaceIndex = buildIndex(filePlaces, false);
function fileQuery(text) {
    const value = normalized(text);
    if (value === "파일 위치" || value === "file locations") return "";
    const match = /^(?:파일|files|places)\s*:\s*(.*)$/.exec(value);
    return match ? match[1].trim().slice(0,120) : null;
}
function filePlaceMatches(query) {
    if (typeof query !== "string") return [];
    const wanted = normalized(query).slice(0,120);
    // Only names/keywords can be searched. No paths, URLs or command syntax.
    if (/[\/\\:]/.test(wanted)) return [];
    return wanted ? ranked(filePlaceIndex,wanted,"",false).map(result=>result.entry) : filePlaces.slice();
}

// Unlike keyword search, filesystem paths are literal and case-sensitive.
// Only normalize the namespace, never the path that follows it.
function folderQuery(text) {
    if (typeof text !== "string") return null;
    const match = /^(?:폴더|folder)[ \t]*[:：][ \t]*([\s\S]*)$/i.exec(text);
    return match ? match[1] : null;
}
function validFolderPath(path) {
    return typeof path === "string" && path.length > 0 && path.length <= 4096
        && (path.startsWith("~/") || path.startsWith("/"))
        && !path.includes("//") && !path.includes("\\")
        && !path.split("/").includes("..")
        && !/[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/.test(path);
}

// Trash is a navigation command, never a deletion or empty-trash command.
function isTrashQuery(text) {
    return ["휴지통","삭제한 파일","trash","recycle bin"].includes(normalized(text));
}

// Explicit local recent-history search, separate from the fixed folder shortcuts.
// Preserve the query's original case; the provider normalizes and casefolds it.
function recentFileQuery(text) {
    const value = String(text || "").normalize("NFKC").trim();
    const match = /^(?:최근\s*파일|recent\s+files?)\s*:\s*(.*)$/i.exec(value);
    return match ? match[1].trim() : null;
}

function validRecentRows(rows) {
    return Array.isArray(rows) && rows.length <= 20
        && rows.every(row => row && typeof row.id === "string" && /^[0-9a-f]{64}$/.test(row.id)
            && typeof row.name === "string" && row.name.length > 0 && row.name.length <= 4096
            && typeof row.folder === "string" && row.folder.startsWith("/") && row.folder.length <= 8192
            && typeof row.canOpen === "boolean")
        && new Set(rows.map(row => row.id)).size === rows.length;
}

function validRecentUri(uri) {
    if (typeof uri !== "string" || !uri.startsWith("file:///") || /[?#\x00-\x1f]/.test(uri)) return false;
    try {
        const path = decodeURIComponent(uri.slice(7));
        return path.startsWith("/") && !path.startsWith("//") && !path.split("/").includes("..")
            && !/[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/.test(path);
    } catch (_) { return false; }
}

// A recent-history deletion is bound to the exact list the user confirmed.
function sameRecentApps(a, b) {
    return Array.isArray(a) && Array.isArray(b) && a.length === b.length
        && a.every((id,index) => id === b[index]);
}
// Remove only the named history record from the list shown when the menu
// opened. A changed list requires a fresh explicit action, never a broad clear.
function forgetRecentApp(ids, expected, id) {
    if (!sameRecentApps(ids, expected) || typeof id !== "string" || !/^[\w.-]{1,120}$/.test(id)
            || !ids.includes(id)) return ids;
    return ids.filter(value => value !== id);
}
// While a privacy change is in flight, stop recording if either snapshot says no.
function recentRecordingAllowed(saved, pending) {
    return saved !== false && pending !== false;
}
const recentAppLimit = 7;
function recordRecentApp(ids, id) {
    if (typeof id !== "string" || !/^[\w.-]{1,120}$/.test(id)) return ids;
    return [id].concat(ids.filter(value => value !== id)).slice(0, recentAppLimit);
}

// A shared settings object can serve several outputs. Keep only unresolved
// menu clicks for that object, never a page, scene, launcher or settings copy.
// This library outlives the drawer, including a queued desktop helper request.
const pendingRecents = new WeakMap();
function mayRecordRecent(theme) {
    return !!theme && recentRecordingAllowed(theme.recentAppsRecording,
        theme.editingOptions ? theme.editingOptions.recentAppsRecording : undefined);
}
function cancelRecentApps(theme, id) {
    const queue = pendingRecents.get(theme);
    if (!queue) return;
    for (let i = queue.length - 1; i >= 0; --i) {
        if (id === undefined || queue[i].id === id) queue.splice(i, 1);
        else queue[i].newer = queue[i].newer.filter(value => value !== id);
    }
}
function recentAppReceipt(theme, id) {
    if (!mayRecordRecent(theme) || !recordRecentApp([], id).length) return null;
    let queue = pendingRecents.get(theme);
    if (!queue) {
        queue = [];
        pendingRecents.set(theme, queue);
        // Also observe a setting change made while no drawer is alive.
        const observe = () => { if (!mayRecordRecent(theme)) cancelRecentApps(theme); };
        if (theme.recentAppsRecordingChanged) theme.recentAppsRecordingChanged.connect(observe);
        if (theme.editingOptionsChanged) theme.editingOptionsChanged.connect(observe);
    }
    const ticket = {id: id, newer: []};
    queue.push(ticket);
    return outcome => {
        const index = queue.indexOf(ticket);
        if (index < 0) return; // cancelled or already answered
        queue.splice(index, 1);
        // Native focus returns a boolean. Detached apps have no launch
        // receipt: a completed dispatch is not proof that a window appeared.
        if (outcome !== true && outcome !== "accepted" && outcome !== "dispatched") return;
        if (!mayRecordRecent(theme) || ticket.newer.includes(id) || ticket.newer.length >= recentAppLimit) return;
        const options = theme.editingOptions || theme;
        const ids = Array.isArray(options.recentApps) ? options.recentApps : [];
        // A slow helper must not jump ahead of later successful clicks.
        // Only reorder IDs still present in the newest requested settings.
        const front = ids.filter(value => ticket.newer.includes(value));
        const rest = ids.filter(value => !ticket.newer.includes(value));
        const next = front.concat(recordRecentApp(rest, id)).slice(0, recentAppLimit);
        // setOption can synchronously retire tickets or start another launch.
        const older = queue.slice(0, index);
        if (!sameRecentApps(ids, next) && theme.setOption("recentApps", next) === false) return;
        for (const other of older) {
            if (queue.includes(other)) other.newer = recordRecentApp(other.newer, id);
        }
    };
}

// Query-only fallback work is shared across all rows in this search.
function prepareWindowQuery(text) {
    const query = normalized(text);
    const fallbacks = new Map();
    function fallback(term) {
        let rule = fallbacks.get(term);
        if (rule === undefined) {
            const compact = term.replace(/\s+/g, "");
            rule = {
                compact,
                initial: isInitialsQuery(term),
                spacing: term.length >= 3 && /^[가-힣]+$/.test(term),
                latin: compact.length >= 2 && /^[a-z]+$/.test(compact),
                keys: undefined
            };
            fallbacks.set(term, rule);
        }
        return rule;
    }
    return {query, terms: query.split(/\s+/), fallback};
}

function windowFields(row) {
    const title = normalized(row.title);
    const name = normalized(title + " " + (row.appId || "") + " " + (row.icon || ""));
    return {title, name};
}

// Try the whole phrase, then require every term to match the same window.
function matchesPreparedWindow(fields, prepared) {
    const {title, name} = fields;
    // Title-only conversions are still lazy and shared across terms in one row.
    let compactTitle, titleInitials, titleKeys;
    function matchesTerm(term) {
        if (name.includes(term)) return true;
        const rule = prepared.fallback(term);
        if (rule.initial) {
            if (titleInitials === undefined) titleInitials = initials(title);
            if (titleInitials.includes(rule.compact)) return true;
        }
        // Allow omitted Hangul spacing without joining across punctuation.
        if (rule.spacing) {
            if (compactTitle === undefined) compactTitle = title.replace(/\s+/g, "");
            if (compactTitle.includes(term)) return true;
        }
        if (rule.keys === undefined) rule.keys = keyboardText(term);
        if (rule.keys.length >= 2 && name.includes(rule.keys)) return true;
        if (!rule.latin) return false;
        if (titleKeys === undefined)
            titleKeys = title.split(/\s+/).map(word => keyboardText(word)).filter(Boolean);
        return titleKeys.some(wordKeys => wordKeys.startsWith(rule.compact)
            || (rule.compact.length >= 3 && wordKeys.includes(rule.compact)));
    }
    return matchesTerm(prepared.query) || (prepared.terms.length > 1 && prepared.terms.every(matchesTerm));
}

function matchesWindow(row, text) {
    const prepared = prepareWindowQuery(text);
    return !prepared.query || matchesPreparedWindow(windowFields(row), prepared);
}

// A colon deliberately separates window activation from ordinary app search.
function windowQuery(text) {
    const match = /^(?:창|window|windows)\s*:\s*(.*)$/.exec(normalized(text));
    return match ? match[1].trim().slice(0, 120) : null;
}
// Exact window titles and app identities beat incidental mentions. Keep the
// monitor's order inside each tier (and for an empty query).
function windowMatchTier(row, fields, query, terms) {
    const title = fields.title;
    const appId = normalized(row.appId).replace(/\.desktop$/, "");
    if (title === query) return 0;
    if (appId === query || appId.split(".").pop() === query) return 1;
    if (title.startsWith(query)) return 2;
    if (terms.every(term => title.includes(term))) return 3;
    if (terms.every(term => fields.name.includes(term))) return 4;
    return 5; // Existing Hangul initials, spacing and keyboard-layout recovery.
}
function windowMatches(rows, query) {
    if (!Array.isArray(rows) || typeof query !== "string") return [];
    const wanted = normalized(query);
    // Preserve the normalization previously applied by matchesWindow after
    // ranking's normalization. Lowercasing can leave a decomposed sequence.
    const prepared = prepareWindowQuery(wanted);
    const terms = prepared.query === wanted ? prepared.terms : wanted.split(/\s+/);
    // Quarantine every repeated ID, even when only one row matches.
    const unique = new Map();
    for (const row of rows) {
        if (!row || typeof row.id !== "string" || !row.id) continue;
        unique.set(row.id, unique.has(row.id) ? null : row);
    }
    const tiers = [[], [], [], [], [], []];
    for (const row of unique.values()) {
        if (!validWindowTarget(row)) continue;
        if (!wanted) {
            tiers[0].push(row);
            continue;
        }
        const fields = windowFields(row);
        if (matchesPreparedWindow(fields, prepared))
            tiers[windowMatchTier(row, fields, wanted, terms)].push(row);
    }
    return [].concat.apply([], tiers);
}
function validWindowTarget(row) {
    return !!row && typeof row.id === "string" && row.id.length > 0
        && typeof row.appId === "string" && typeof row.title === "string";
}

// Copy identity fields so a mutable monitor row cannot rewrite captured intent.
function captureWindowTarget(row) {
    return validWindowTarget(row) ? {id: row.id, appId: row.appId, title: row.title} : null;
}

// A title or app change invalidates a captured result. Moving the same window
// to another screen does not invalidate it.
function sameWindowTarget(before, after) {
    return validWindowTarget(before) && validWindowTarget(after) && before.id === after.id
        && before.appId === after.appId && before.title === after.title;
}

function resolveWindowTarget(before, rows) {
    if (!validWindowTarget(before) || !Array.isArray(rows)) return null;
    let current = null;
    for (const row of rows) {
        if (!row || row.id !== before.id) continue;
        if (current !== null) return null;
        current = row;
    }
    return sameWindowTarget(before, current) ? current : null;
}

// A search result is a snapshot of intent, not permission to replace a timer
// that another output may have started while this result was focused.
function timerHasSession(timer) {
    return !!timer && (timer.active === true || timer.running === true
        || timer.paused === true || timer.finished === true);
}
function timerSearchAction(scene, label, hint, symbol, start) {
    const timer = scene.shellTimer;
    if (!timer) return null;
    const view = timerHasSession(timer);
    return {exact: true, label: view ? "현재 타이머 보기" : label,
        hint: view ? (timer.finished ? "완료 확인" : timer.paused ? "일시 정지 중" : "진행 중") : hint,
        symbol: symbol, destination: view ? "controls//timerCurrent" : "",
        run: () => {
            const current = scene.shellTimer;
            if (view || timerHasSession(current)) {
                if (scene.openPage("controls") !== false && typeof scene.focusSetting === "function")
                    scene.focusSetting("timerCurrent");
                return;
            }
            if (current && start(current) !== false) scene.page = "";
        }};
}
