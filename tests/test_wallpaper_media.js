// SPDX-License-Identifier: MIT
// No third-party packages: execute the same JS imported by production QML.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const media = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, "../companion-shell/weather/WallpaperMedia.js"), "utf8")
    .replace(/^\.pragma library\s*$/m, ""), media);

const inspect = value => JSON.parse(JSON.stringify(media.inspectSource(value)));

test("local Korean and emoji paths are encoded as file URLs", () => {
    assert.deepEqual(inspect("/home/사용자/배경 #1?.gif"),
        {source: "file:///home/%EC%82%AC%EC%9A%A9%EC%9E%90/%EB%B0%B0%EA%B2%BD%20%231%3F.gif", kind: "gif", error: ""});
    assert.deepEqual(inspect("file:///tmp/%F0%9F%8C%A7.MP4"),
        {source: "file:///tmp/%F0%9F%8C%A7.MP4", kind: "video", error: ""});
});

test("empty, remote and unsupported inputs are rejected without throwing", () => {
    for (const value of ["", null, undefined])
        assert.deepEqual(inspect(value), {source: "", kind: "", error: ""});
    assert.equal(inspect("https://example.com/a.gif").error, "local-only");
    assert.equal(inspect("//host/a.gif").error, "local-only");
    assert.equal(inspect("/tmp/a.png").error, "format");
    assert.equal(inspect("file:///tmp/%E0%A4%A.gif").error, "invalid");
});

test("an unpaired surrogate in a path is invalid instead of throwing URIError", () => {
    for (const value of ["/tmp/\uD800.gif", "/tmp/\uDC00x.mp4", "/tmp/ok\uD83C.webm"])
        assert.deepEqual(inspect(value), {source: "", kind: "", error: "invalid"}, JSON.stringify(value));
    // A correctly paired emoji stays valid.
    assert.equal(inspect("/tmp/🌧.gif").error, "");
});
