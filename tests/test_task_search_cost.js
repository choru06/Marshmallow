// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const load = require("./qml_js_loader.js");

function reference(logic, items, query) {
    const terms = logic.searchTerms(query);
    if (!terms.length) return items;
    const fuzzy = terms.map(term => term.length >= 2 && logic.Launcher.isInitialsQuery(term));
    return items.filter(item => {
        if (!item || typeof item.text !== "string") return false;
        const text = item.text.normalize("NFKC").toLocaleLowerCase();
        const leading = fuzzy.some(Boolean) ? logic.Launcher.initials(text) : "";
        return terms.every((term, i) => text.includes(term) || (fuzzy[i] && leading.includes(term)));
    });
}

test("mixed query rejects literal misses before decomposing Hangul and decomposes survivors at most once", () => {
    const logic = load("TasksLogic.js");
    const items = [
        {text: "Blender 캐릭터 리깅"}, {text: "Blender ㅋㄹㅌ ㄹㄱ"},
        {text: "캐릭터 리깅"}, {text: "Blender 캐릭터 텍스처"},
        {text: "Blender 렌더링"}, null, {text: 42}
    ];
    const original = logic.Launcher.initials;
    const calls = [];
    logic.Launcher.initials = text => { calls.push(text); return original(text); };
    // Put literal terms last: their position must not force work on rejected rows.
    assert.deepEqual(Array.from(logic.searchTasks(items, "ㅋㄹㅌ ㄹㄱ blender")), items.slice(0, 2));
    const rowTexts = new Set(items.filter(item => item && typeof item.text === "string")
        .map(item => item.text.normalize("NFKC").toLocaleLowerCase()));
    assert.deepEqual(calls.filter(text => rowTexts.has(text)),
        ["blender 캐릭터 리깅", "blender 캐릭터 텍스처", "blender 렌더링"]);
});

test("optimized search preserves reference results, source objects and order", () => {
    const logic = load("TasksLogic.js");
    const titles = ["Blender 캐릭터 리깅", "ＢＬＥＮＤＥＲ 렌더링", "캐릭터 텍스처", "모델링 ㅋ", "ㅋㄹㅌ ㄹㄱ",
        "캐릭터".normalize("NFD"), "Cafe\u0301 💡", "렌더 검수", "ᄏᄅᄐ", "ASCII only", ""];
    const items = titles.map((text, id) => ({text, id, done: id % 2 === 0})).concat([null, {text: 7}]);
    const terms = ["", "blender", "ＢＬＥＮＤＥＲ", "ㅋ", "ㅋㄹㅌ", "ᄏᄅᄐ", "ㄹㄱ", "ㅌㅅㅊ", "CAFÉ", "💡", "없는 단어", "검수"];
    for (const a of terms) for (const b of terms) {
        const query = a + " " + b;
        assert.deepEqual(Array.from(logic.searchTasks(items, query)), reference(logic, items, query), query);
    }
    assert.equal(logic.searchTasks(items, "  "), items);
});
