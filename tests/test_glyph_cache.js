// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const load = require("./qml_js_loader");

test("tint LRU keeps recent URLs and evicts the least recent", () => {
    const cache = load("GlyphCache.js");
    cache.store("icon.svg", '<svg fill="#212121" stroke="currentColor"/>');
    const url = cache.url("icon.svg", "#ff0000");
    assert.equal((decodeURIComponent(url).match(/#ff0000/g) || []).length, 2);
    for (let i = 0; i < cache.toneLimit; ++i) {
        assert.equal(cache.url("icon.svg", "#ff0000"), url);
        cache.url("icon.svg", "#" + i.toString(16).padStart(6, "0"));
    }
    assert.equal(cache.tinted.size, cache.toneLimit);
    assert.ok(cache.tinted.has("icon.svg|#ff0000"));
    assert.ok(!cache.tinted.has("icon.svg|#000000"));
    assert.equal(cache.reads, 1);
    assert.equal(cache.url("unknown.svg", "#ff0000"), "");
    cache.store("missing.svg", null);
    assert.equal(cache.url("missing.svg", "#ff0000"), "");
});
