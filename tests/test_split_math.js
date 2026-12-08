// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { test } = require("node:test");
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/SplitMath.js"), "utf8");
const split = vm.runInNewContext(source.replace(/^\.pragma library\s*$/m, "")
    + "\n({parseWon, parsePeople, parseRate, formatWon, formatRate, splitBill, exactBill, discountFromRate, rateFromPrices,"
    + " divFloor, divCeil, divRound, MAX_WON, MAX_PEOPLE})");

test("won input accepts plain digits, thousand commas and a trailing 원", () => {
    for (const [text, value] of [["12500", 12500], ["12,500", 12500], ["12,500원", 12500], [" 1,000,000 ", 1000000],
        ["0", 0], ["007", 7], ["100,000,000,000", 100000000000]])
        assert.deepEqual({...split.parseWon(text)}, {ok: true, value}, text);
});

test("won input rejects empty, negative, malformed and oversized values", () => {
    for (const [text, error] of [["", "empty"], ["  ", "empty"], [null, "empty"], ["-1", "negative"], ["−500", "negative"],
        ["1,2", "invalid"], ["12,50", "invalid"], [",500", "invalid"], ["1.5", "invalid"], ["1e3", "invalid"],
        ["abc", "invalid"], ["100,000,000,001", "tooLarge"], ["99999999999999999999", "tooLarge"]])
        assert.equal(split.parseWon(text).error, error, String(text));
});

test("won formatting groups thousands in Korean style", () => {
    assert.equal(split.formatWon(12500), "12,500원");
    assert.equal(split.formatWon(0), "0원");
    assert.equal(split.formatWon(999), "999원");
    assert.equal(split.formatWon(100000000000), "100,000,000,000원");
});

test("people must be a whole number from 1 to the maximum", () => {
    assert.equal(split.parsePeople("4").value, 4);
    assert.equal(split.parsePeople("4명").value, 4);
    for (const [text, error] of [["0", "zero"], ["000", "zero"], ["", "empty"], ["-2", "negative"], ["2.5", "invalid"],
        ["1000", "tooLarge"], ["123456", "tooLarge"]])
        assert.equal(split.parsePeople(text).error, error, text);
});

test("an even split leaves nothing over", () => {
    const result = split.splitBill("50,000", "4", 1);
    assert.equal(result.ok, true);
    assert.equal(result.share, 12500);
    assert.equal(result.text, "12,500원");
    assert.equal(result.surplus, 0);
    assert.equal(result.exact, true);
});

test("shares round up to the chosen unit and report the surplus", () => {
    const cases = [
        ["10,000", "3", 1, 3334, 2],
        ["10,000", "3", 100, 3400, 200],
        ["10,000", "3", 1000, 4000, 2000],
        ["1", "999", 1000, 1000, 998999],
        ["100,000,000,000", "7", 1, 14285714286, 2]
    ];
    for (const [total, people, unit, share, surplus] of cases) {
        const result = split.splitBill(total, people, unit);
        assert.equal(result.share, share, `${total}/${people}@${unit}`);
        assert.equal(result.surplus, surplus, `${total}/${people}@${unit}`);
        assert.equal(result.collected, share * Number(people));
        assert.ok(result.collected >= result.total);
        assert.ok(result.surplus < Number(people) * unit);
    }
});

test("unknown rounding units fall back to whole won", () => {
    assert.equal(split.splitBill("10,000", "3", 7).unit, 1);
    assert.equal(split.splitBill("10,000", "3", "100").unit, 100);
});

test("split errors name the field and explain it in Korean", () => {
    assert.deepEqual({...split.splitBill("", "4", 1)}, {ok: false, field: "total", error: "총액을 입력하세요."});
    assert.equal(split.splitBill("0", "4", 1).error, "총액은 1원 이상이어야 합니다.");
    assert.equal(split.splitBill("10,000", "0", 1).field, "people");
    assert.equal(split.splitBill("10,000", "0", 1).error, "인원은 1명 이상이어야 합니다.");
    assert.equal(split.splitBill("-5", "2", 1).error, "총액은 0원 이상이어야 합니다.");
    assert.match(split.splitBill("1,000,000,000,000", "2", 1).error, /1,000억/);
});

test("discount rate gives the discount and final price in exact won", () => {
    const result = split.discountFromRate("39,900", "15");
    assert.equal(result.ok, true);
    assert.equal(result.discount, 5985);
    assert.equal(result.final, 33915);
    assert.equal(result.text, "33,915원");
    assert.equal(result.rounded, false);
    // 0.1 + 0.2 style float drift would show up here; integer math does not.
    const tricky = split.discountFromRate("1,005", "10");
    assert.equal(tricky.discount, 101);  // 100.5 rounds half up
    assert.equal(tricky.final, 904);
    assert.equal(tricky.rounded, true);
    assert.equal(split.discountFromRate("10,000", "12.5").discount, 1250);
    assert.equal(split.discountFromRate("10,000", "0").final, 10000);
    assert.equal(split.discountFromRate("10,000", "100%").final, 0);
    assert.equal(split.discountFromRate("100,000,000,000", "33.33").discount, 33330000000);
});

test("discount rate input is limited to 0-100 percent with two decimals", () => {
    assert.equal(split.parseRate("12.5").value, 1250);
    assert.equal(split.parseRate("12.").value, 1200);
    assert.equal(split.parseRate("0.01").value, 1);
    for (const [text, error] of [["", "empty"], ["-5", "negative"], ["100.01", "tooLarge"], ["1000", "tooLarge"],
        ["1.234", "invalid"], ["abc", "invalid"]])
        assert.equal(split.parseRate(text).error, error, text);
    assert.equal(split.discountFromRate("10,000", "120").error, "할인율은 0~100% 사이여야 합니다.");
    assert.equal(split.discountFromRate("", "10").error, "정가를 입력하세요.");
    assert.equal(split.discountFromRate("0", "10").error, "정가는 1원 이상이어야 합니다.");
});

test("rate from list and sale prices", () => {
    const result = split.rateFromPrices("50,000", "40,000");
    assert.equal(result.ok, true);
    assert.equal(result.discount, 10000);
    assert.equal(result.text, "20%");
    assert.equal(result.rounded, false);
    const third = split.rateFromPrices("30,000", "20,000");
    assert.equal(third.text, "33.33%");
    assert.equal(third.rounded, true);
    assert.equal(split.rateFromPrices("1,000", "875").text, "12.5%");
    assert.equal(split.rateFromPrices("1,000", "0").text, "100%");
    assert.equal(split.rateFromPrices("1,000", "1,000").text, "0%");
    assert.equal(split.rateFromPrices("1,000", "1,200").error, "판매가가 정가보다 큽니다.");
    assert.equal(split.rateFromPrices("1,000", "").error, "판매가를 입력하세요.");
    assert.equal(split.rateFromPrices("1,000", "").field, "sale");
});

test("rate formatting trims trailing zero decimals", () => {
    assert.equal(split.formatRate(1250), "12.5%");
    assert.equal(split.formatRate(1205), "12.05%");
    assert.equal(split.formatRate(1200), "12%");
});

test("integer division helpers stay exact at the largest supported products", () => {
    const big = split.MAX_WON * 10000;
    assert.ok(Number.isSafeInteger(big));
    assert.equal(split.divFloor(big - 1, 10000), split.MAX_WON - 1);
    assert.equal(split.divCeil(big + 1, 10000), split.MAX_WON + 1);
    assert.equal(split.divRound(15, 10), 2);
    assert.equal(split.divRound(14, 10), 1);
    assert.equal(split.divCeil(split.MAX_WON, split.MAX_PEOPLE * 1000) * split.MAX_PEOPLE * 1000 >= split.MAX_WON, true);
});

test("exact allocation covers the total without collecting surplus", () => {
    for (const [total, people, groups] of [
        ["10000","3",[[1,3334],[2,3333]]],
        ["10001","3",[[2,3334],[1,3333]]],
        ["50000","4",[[4,12500]]],
        ["1","999",[[1,1],[998,0]]],
        ["100000000000","999",[[100,100100101],[899,100100100]]],
        ["999","1",[[1,999]]]
    ]) {
        const r = split.exactBill(total, people);
        assert.equal(r.ok,true);
        assert.deepEqual(Array.from(r.groups, g => [g.people, g.share]), groups);
        assert.equal(r.groups.reduce((n,g)=>n+g.people,0),Number(people));
        assert.equal(r.groups.reduce((n,g)=>n+g.people*g.share,0),Number(total));
        assert.ok(r.groups[0].share-r.groups[r.groups.length-1].share<=1);
    }
    const result=split.exactBill("10,000","3");
    assert.equal(result.text,"3,334원 / 3,333원");
    assert.equal(result.detail,"1명 × 3,334원 + 2명 × 3,333원 = 10,000원 · 남는 돈 없음");
    assert.equal(result.copyValue,result.detail);
    assert.equal(split.exactBill("50000","4").text,"1인당 12,500원");
    for (const [total,people] of [["","3"],["0","3"],["100","0"],["100","1000"]])
        assert.deepEqual({...split.exactBill(total,people)},{...split.splitBill(total,people,1)});
});

test("internal spaces and line breaks cannot concatenate monetary tokens", () => {
    for (const text of ["1 2", "1\t2", "100\n200", "1\u00a0000", "1, 000", "1,00 0", "12 500원"]) {
        assert.equal(split.parseWon(text).error, "invalid", text);
        assert.equal(split.splitBill(text, "4", 1).ok, false);
        assert.equal(split.exactBill(text, "4").ok, false);
        assert.equal(split.discountFromRate(text, "10").ok, false);
        assert.equal(split.rateFromPrices("50000", text).ok, false);
    }
    for (const text of ["1 2", "1\n2", "1\u30002명"]) {
        assert.equal(split.parsePeople(text).error, "invalid");
        assert.equal(split.splitBill("10000", text, 1).ok, false);
    }
    for (const text of ["1 5%", "1 .5", "1. 5", "1\n0"]) {
        assert.equal(split.parseRate(text).error, "invalid");
        assert.equal(split.discountFromRate("10000", text).ok, false);
    }
});
test("unit spacing and width variants remain explicit and exact", () => {
    for (const [text, value] of [[" 12,500 원 ", 12500], ["１２，５００　원", 12500], ["００７", 7]])
        assert.equal(split.parseWon(text).value, value);
    assert.equal(split.parsePeople(" ４ 명 ").value, 4);
    assert.equal(split.parseRate("１２．５ ％").value, 1250);
    assert.equal(split.parseWon("－１").error, "negative");
    assert.equal(split.parseWon("①").error, "invalid");
    assert.equal(split.parseWon(["12"]).error, "invalid");
    assert.equal(split.splitBill("１２，５００ 원", "５ 명", 1).share, 2500);
    assert.equal(split.discountFromRate("１０，０００ 원", "１２．５％").final, 8750);
});
