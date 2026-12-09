// SPDX-License-Identifier: MIT
.pragma library

// Pure draws for the random picker. Every function takes the random source
// as an argument (a function returning [0, 1), like Math.random) so tests
// can replay exact sequences.

var MAX_PICK = 100;
var MAX_ITEMS = 500;
var MAX_RANGE = 999999999;
var DICE_SIDES = [4, 6, 8, 10, 12, 20];
var WORDS = 4294967296;
var ATTEMPTS = 64;

// An unbiased index in [0, n). The source is read as a 32-bit word and split
// into n equal blocks; the few words left over are redrawn, so no result is
// more likely than another. Returns -1 if the source misbehaves.
function randomIndex(n, rng) {
    if (!(n >= 1 && n <= WORDS && Math.floor(n) === n) || typeof rng !== "function") return -1;
    var bucket = Math.floor(WORDS / n);
    for (var attempt = 0; attempt < ATTEMPTS; attempt++) {
        var value;
        try { value = rng(); } catch (error) { return -1; }
        if (!Number.isFinite(value) || value < 0 || value >= 1) return -1;
        var index = Math.floor(Math.floor(value * WORDS) / bucket);
        if (index < n) return index;
    }
    return -1;
}

// Fisher-Yates on a copy. Returns null if the source fails.
function shuffle(values, rng) {
    var result = values.slice();
    for (var i = result.length - 1; i > 0; i--) {
        var j = randomIndex(i + 1, rng);
        if (j < 0) return null;
        var held = result[i];
        result[i] = result[j];
        result[j] = held;
    }
    return result;
}

// The first `count` entries of a Fisher-Yates shuffle over 0..size-1, kept in
// a sparse map so a huge range does not allocate every number.
function sampleIndexes(size, count, rng) {
    var moved = {};
    var result = [];
    for (var i = 0; i < count; i++) {
        var r = randomIndex(size - i, rng);
        if (r < 0) return null;
        var j = i + r;
        var atJ = moved.hasOwnProperty(j) ? moved[j] : j;
        moved[j] = moved.hasOwnProperty(i) ? moved[i] : i;
        result.push(atJ);
    }
    return result;
}

function parseInteger(text) {
    var value = String(text === undefined || text === null ? "" : text).replace(/[\uFF10-\uFF19\uFF0B\uFF0D\uFF0C]/g, c => String.fromCharCode(c.charCodeAt(0) - 0xFEE0)).trim().replace(/^−/, "-");
    if (!/^[+-]?(\d{1,3}(,\d{3})+|\d{1,12})$/.test(value)) return null;
    var number = Number(value.replace(/,/g, ""));
    return Number.isSafeInteger(number) ? number : null;
}

// Lines and commas (including the Korean "、" and the full-width "，")
// separate entries; blank and whitespace-only entries are dropped.
function parseItems(text) {
    var value = String(text || "");
    var items = [];
    var segments = /[^\r\n,，、]+/g;
    var match;
    while ((match = segments.exec(value)) !== null) {
        var item = match[0].trim();
        if (!item.length) continue;
        // A single extra nonempty item proves truncation; ignore the rest.
        if (items.length === MAX_ITEMS) return {items: items, truncated: true};
        items.push(item);
    }
    return {items: items, truncated: false};
}

// Identical trimmed labels are separate tickets unless explicitly deduplicated.
function prepareItems(text, deduplicate) {
    const parsed = parseItems(text);
    const unique = Array.from(new Set(parsed.items));
    return {items:deduplicate === true ? unique : parsed.items,
        duplicates:parsed.items.length-unique.length,truncated:parsed.truncated};
}
function failure(error) {
    return {ok: false, values: [], text: "", detail: "", error: error};
}

function success(values, text, detail) {
    return {ok: true, values: values, text: text, detail: detail || "", error: ""};
}

var SOURCE_FAILED = "뽑지 못했습니다. 다시 누르세요.";
var ITEMS_LIMIT_ERROR = "전체 명단을 최대 " + MAX_ITEMS + "개 항목으로 줄이세요. 일부만 추첨하지 않습니다.";

function readCount(text, maximum) {
    var count = parseInteger(text);
    if (count === null || count < 1) return {error: "개수를 1 이상의 정수로 입력하세요."};
    if (count > maximum) return {error: "한 번에 최대 " + maximum + "개까지 뽑을 수 있습니다. 개수를 줄이세요."};
    return {count: count};
}

function pickNumbers(minText, maxText, countText, allowRepeats, rng) {
    var low = parseInteger(minText);
    if (low === null) return failure("최솟값을 정수로 입력하세요.");
    var high = parseInteger(maxText);
    if (high === null) return failure("최댓값을 정수로 입력하세요.");
    if (Math.abs(low) > MAX_RANGE || Math.abs(high) > MAX_RANGE)
        return failure("범위는 -999,999,999부터 999,999,999까지입니다. 숫자를 줄이세요.");
    if (low > high) { var held = low; low = high; high = held; }
    var wanted = readCount(countText, MAX_PICK);
    if (wanted.error) return failure(wanted.error);
    var size = high - low + 1;
    if (!allowRepeats && wanted.count > size)
        return failure("범위에 숫자가 " + size + "개뿐입니다. 개수를 줄이거나 중복 허용을 켜세요.");
    var values = [];
    if (allowRepeats) {
        for (var i = 0; i < wanted.count; i++) {
            var r = randomIndex(size, rng);
            if (r < 0) return failure(SOURCE_FAILED);
            values.push(low + r);
        }
    } else {
        var indexes = sampleIndexes(size, wanted.count, rng);
        if (!indexes) return failure(SOURCE_FAILED);
        values = indexes.map(function (index) { return low + index; });
    }
    return success(values, values.join(", "),
        low + "~" + high + (allowRepeats ? " · 중복 허용" : " · 중복 없음"));
}

function pickItems(text, countText, rng, deduplicate) {
    var parsed = prepareItems(text,deduplicate);
    if (parsed.truncated) return failure(ITEMS_LIMIT_ERROR);
    if (parsed.items.length === 0) return failure("항목을 줄바꿈이나 쉼표로 나눠 입력하세요.");
    var wanted = readCount(countText, MAX_PICK);
    if (wanted.error) return failure(wanted.error);
    if (wanted.count > parsed.items.length)
        return failure("항목이 " + parsed.items.length + "개뿐입니다. 개수를 줄이세요.");
    var indexes = sampleIndexes(parsed.items.length, wanted.count, rng);
    if (!indexes) return failure(SOURCE_FAILED);
    var values = indexes.map(function (index) { return parsed.items[index]; });
    return success(values, values.join(", "), parsed.items.length + "개 중 " + values.length + "개");
}

function shuffleItems(text, rng, deduplicate) {
    var parsed = prepareItems(text,deduplicate);
    if (parsed.truncated) return failure(ITEMS_LIMIT_ERROR);
    if (parsed.items.length === 0) return failure("항목을 줄바꿈이나 쉼표로 나눠 입력하세요.");
    var values = shuffle(parsed.items, rng);
    if (!values) return failure(SOURCE_FAILED);
    return success(values, values.map(function (value, index) { return (index + 1) + ". " + value; }).join("\n"),
        values.length + "개 순서");
}

// A complete, unbiased shuffle precedes balanced partitioning. Reject a
// truncated roster rather than quietly leaving participants out.
function groupItems(text, countText, rng, deduplicate) {
    const parsed = prepareItems(text,deduplicate);
    if (parsed.truncated) return failure(ITEMS_LIMIT_ERROR);
    if (parsed.duplicates && deduplicate !== true)
        return failure("중복 항목이 있습니다. 이름을 구분하거나 중복 제외를 켜세요.");
    const count = parseInteger(countText), size = parsed.items.length;
    if (count === null || count < 2 || count > size || count > MAX_PICK)
        return failure("팀 수를 2 이상, 항목 수 이하 (최대 " + MAX_PICK + "팀)로 입력하세요.");
    const values = shuffle(parsed.items,rng);
    if (!values) return failure(SOURCE_FAILED);
    const groups = [];
    let offset = 0;
    for (let index = 0; index < count; index++) {
        const length = Math.floor(size/count) + (index < size%count ? 1 : 0);
        groups.push(values.slice(offset,offset+length));
        offset += length;
    }
    const textResult = groups.map((group,index) => (index+1) + "팀 (" + group.length + "명)\n"
        + group.join(", ")).join("\n\n");
    return Object.assign(success(values,textResult,size + "명 · " + count + "팀"
        + (deduplicate === true && parsed.duplicates ? " · 중복 " + parsed.duplicates + "개 제외" : "")),{groups:groups});
}

function rollDice(countText, sides, rng) {
    if (DICE_SIDES.indexOf(sides) < 0) return failure("주사위 면 수를 다시 고르세요.");
    var wanted = readCount(countText, MAX_PICK);
    if (wanted.error) return failure(wanted.error);
    var values = [];
    var total = 0;
    for (var i = 0; i < wanted.count; i++) {
        var r = randomIndex(sides, rng);
        if (r < 0) return failure(SOURCE_FAILED);
        values.push(r + 1);
        total += r + 1;
    }
    return success(values, values.join(", "), sides + "면 " + values.length + "개 · 합계 " + total);
}

function flipCoins(countText, rng) {
    var wanted = readCount(countText, MAX_PICK);
    if (wanted.error) return failure(wanted.error);
    var values = [];
    var heads = 0;
    for (var i = 0; i < wanted.count; i++) {
        var r = randomIndex(2, rng);
        if (r < 0) return failure(SOURCE_FAILED);
        values.push(r === 0 ? "앞면" : "뒷면");
        if (r === 0) heads++;
    }
    return success(values, values.join(", "), "앞면 " + heads + " · 뒷면 " + (values.length - heads));
}
