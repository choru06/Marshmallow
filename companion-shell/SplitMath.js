// SPDX-License-Identifier: MIT
// Bill splitting and discount arithmetic in whole won. Every intermediate
// value stays an exact integer below 2^53, so no result picks up a
// floating-point remainder.
.pragma library

var MAX_WON = 100000000000;      // 1,000억 원
var MAX_PEOPLE = 999;
var RATE_SCALE = 10000;          // 1% = 100, so rates keep two decimals.
var UNITS = [1, 100, 1000];

function trimmed(text, suffix) {
    if (text === undefined || text === null) return "";
    if (typeof text !== "string" && typeof text !== "number") return "invalid";
    // Only normalize width variants of the numeric alphabet, not arbitrary
    // compatibility characters. Never concatenate separate numeric tokens.
    var value = String(text).replace(/[\uFF10-\uFF19\uFF0C\uFF0E\uFF05\uFF0D]/g,
        function (c) { return String.fromCharCode(c.charCodeAt(0) - 0xFEE0); }).trim();
    return value.replace(suffix, "").trim();
}

// Exact floor(a / b) for non-negative safe integers.
function divFloor(a, b) {
    var q = Math.floor(a / b);
    while (q * b > a) q--;
    while ((q + 1) * b <= a) q++;
    return q;
}

function divCeil(a, b) {
    var q = divFloor(a, b);
    return q * b < a ? q + 1 : q;
}

// Round half up.
function divRound(a, b) {
    return divFloor(2 * a + b, 2 * b);
}

function groupDigits(digits) {
    return digits.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
}

function formatWon(value) {
    var n = Math.round(Number(value));
    if (!isFinite(n)) return "";
    return (n < 0 ? "-" : "") + groupDigits(String(Math.abs(n))) + "원";
}

// Accepts "12500", "12,500" and "12,500원". Commas must group thousands.
function parseWon(text) {
    var s = trimmed(text, /원$/);
    if (s === "") return {ok: false, error: "empty"};
    if (/^[-−]/.test(s)) return {ok: false, error: "negative"};
    if (!/^(\d+|\d{1,3}(,\d{3})+)$/.test(s)) return {ok: false, error: "invalid"};
    var digits = s.replace(/,/g, "").replace(/^0+(?=\d)/, "");
    if (digits.length > 12 || Number(digits) > MAX_WON) return {ok: false, error: "tooLarge"};
    return {ok: true, value: Number(digits)};
}

function parsePeople(text) {
    var s = trimmed(text, /명$/);
    if (s === "") return {ok: false, error: "empty"};
    if (/^[-−]/.test(s)) return {ok: false, error: "negative"};
    if (!/^\d+$/.test(s)) return {ok: false, error: "invalid"};
    var digits = s.replace(/^0+(?=\d)/, "");
    if (digits.length > 4 || Number(digits) > MAX_PEOPLE) return {ok: false, error: "tooLarge"};
    if (Number(digits) === 0) return {ok: false, error: "zero"};
    return {ok: true, value: Number(digits)};
}

// Percent with up to two decimals, returned in hundredths of a percent.
function parseRate(text) {
    var s = trimmed(text, /%$/);
    if (s === "") return {ok: false, error: "empty"};
    if (/^[-−]/.test(s)) return {ok: false, error: "negative"};
    var match = /^(\d+)(?:\.(\d{0,2}))?$/.exec(s);
    if (!match) return {ok: false, error: "invalid"};
    var whole = match[1].replace(/^0+(?=\d)/, "");
    if (whole.length > 3) return {ok: false, error: "tooLarge"};
    var fraction = ((match[2] || "") + "00").slice(0, 2);
    var value = Number(whole) * 100 + Number(fraction);
    if (value > 100 * 100) return {ok: false, error: "tooLarge"};
    return {ok: true, value: value};
}

function formatRate(hundredths) {
    var whole = Math.floor(hundredths / 100);
    var fraction = hundredths % 100;
    if (fraction === 0) return whole + "%";
    return whole + "." + (fraction < 10 ? "0" + fraction : String(fraction)).replace(/0$/, "") + "%";
}

// Pick 을/를 and 은/는 from the last syllable's final consonant.
function hasFinal(word) {
    var code = word.charCodeAt(word.length - 1) - 0xAC00;
    return code >= 0 && code < 11172 && code % 28 !== 0;
}

function wonError(code, name) {
    var object = name + (hasFinal(name) ? "을" : "를");
    var topic = name + (hasFinal(name) ? "은" : "는");
    if (code === "empty") return object + " 입력하세요.";
    if (code === "negative") return topic + " 0원 이상이어야 합니다.";
    if (code === "tooLarge") return topic + " 1,000억 원까지 입력할 수 있습니다.";
    if (code === "zero") return topic + " 1원 이상이어야 합니다.";
    return topic + " 숫자로 입력하세요. 쉼표는 세 자리마다 넣습니다. 예: 12,500";
}

function peopleError(code) {
    if (code === "empty") return "인원을 입력하세요.";
    if (code === "zero" || code === "negative") return "인원은 1명 이상이어야 합니다.";
    if (code === "tooLarge") return "인원은 " + MAX_PEOPLE + "명까지 입력할 수 있습니다.";
    return "인원은 정수로 입력하세요. 예: 4";
}

function rateError(code) {
    if (code === "empty") return "할인율을 입력하세요.";
    if (code === "negative" || code === "tooLarge") return "할인율은 0~100% 사이여야 합니다.";
    return "할인율은 숫자로 입력하세요. 소수점은 둘째 자리까지. 예: 15.5";
}

function failure(field, error) {
    return {ok: false, field: field, error: error};
}

// Rounds each share up to `unit` won (1, 100 or 1000) so the total is covered.
function splitBill(totalText, peopleText, unit) {
    var total = parseWon(totalText);
    if (!total.ok) return failure("total", wonError(total.error, "총액"));
    if (total.value === 0) return failure("total", wonError("zero", "총액"));
    var people = parsePeople(peopleText);
    if (!people.ok) return failure("people", peopleError(people.error));
    var step = Number(unit);
    if (UNITS.indexOf(step) < 0) step = 1;
    var share = divCeil(total.value, people.value * step) * step;
    var collected = share * people.value;
    return {
        ok: true,
        total: total.value,
        people: people.value,
        unit: step,
        share: share,
        collected: collected,
        surplus: collected - total.value,
        exact: collected === total.value,
        text: formatWon(share)
    };
}

// Split into at most two groups, whose amounts differ by one won.
// Reuse the existing input limits and messages; never allocate one row per person.
function exactBill(totalText, peopleText) {
    var rounded = splitBill(totalText, peopleText, 1);
    if (!rounded.ok) return rounded;
    var low = divFloor(rounded.total, rounded.people);
    var extra = rounded.total - low * rounded.people;
    var groups = [];
    if (extra) groups.push({people: extra, share: low + 1});
    groups.push({people: rounded.people - extra, share: low});
    var detail = groups.map(function (group) {
        return group.people + "명 × " + formatWon(group.share);
    }).join(" + ") + " = " + formatWon(rounded.total) + " · 남는 돈 없음";
    return {ok: true, groups: groups, total: rounded.total, people: rounded.people,
        text: groups.length === 1 ? "1인당 " + formatWon(low)
            : formatWon(low + 1) + " / " + formatWon(low),
        detail: detail, copyValue: detail};
}

function discountFromRate(priceText, rateText) {
    var price = parseWon(priceText);
    if (!price.ok) return failure("price", wonError(price.error, "정가"));
    if (price.value === 0) return failure("price", wonError("zero", "정가"));
    var rate = parseRate(rateText);
    if (!rate.ok) return failure("rate", rateError(rate.error));
    var discount = divRound(price.value * rate.value, RATE_SCALE);
    return {
        ok: true,
        price: price.value,
        rate: rate.value,
        rateText: formatRate(rate.value),
        discount: discount,
        final: price.value - discount,
        rounded: (price.value * rate.value) % RATE_SCALE !== 0,
        text: formatWon(price.value - discount)
    };
}

function rateFromPrices(priceText, saleText) {
    var price = parseWon(priceText);
    if (!price.ok) return failure("price", wonError(price.error, "정가"));
    if (price.value === 0) return failure("price", wonError("zero", "정가"));
    var sale = parseWon(saleText);
    if (!sale.ok) return failure("sale", wonError(sale.error, "판매가"));
    if (sale.value > price.value) return failure("sale", "판매가가 정가보다 큽니다.");
    var discount = price.value - sale.value;
    var rate = divRound(discount * RATE_SCALE, price.value);
    return {
        ok: true,
        price: price.value,
        sale: sale.value,
        discount: discount,
        rate: rate,
        rounded: (discount * RATE_SCALE) % price.value !== 0,
        text: formatRate(rate)
    };
}
