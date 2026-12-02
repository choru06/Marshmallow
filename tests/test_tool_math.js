// SPDX-License-Identifier: MIT
// No third-party packages: execute the same JS imported by production QML.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const math = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, "../companion-shell/ToolMath.js"), "utf8")
    .replace(/^\.pragma library\s*$/m, ""), math);
let count = 0;
function test(name, run) { run(); count++; console.log("PASS " + name); }
function near(actual, expected, tolerance = 1e-10) {
    assert.ok(Math.abs(actual - expected) <= tolerance * Math.max(1, Math.abs(expected)), `${actual} != ${expected}`);
}

test("strict numeric input accepts grouped, full-width, signed and scientific values", () => {
    for (const [text, value] of [["1,234.5", 1234.5], ["−１２．５", -12.5], [".5", 0.5], ["1e3", 1000], ["0", 0], ["1e12", 1e12]])
        assert.equal(math.number(text), value);
});
test("invalid and out-of-range input never becomes zero or executable code", () => {
    for (const value of ["", " ", "1,2", "1 000", "1,0000", "0x20", "Infinity", "NaN", "2+3", "1;process.exit()", "1e13", null, {}, []])
        assert.equal(math.number(value), null, String(value));
});
test("known metric, imperial, angle and mass conversions", () => {
    for (const [input, kind, from, to, expected] of [
        [1, "length", "in", "mm", 25.4], [3, "length", "ft", "in", 36], [-2, "length", "m", "cm", -200],
        [180, "angle", "deg", "rad", Math.PI], [1, "angle", "turn", "deg", 360],
        [1, "mass", "lb", "g", 453.59237], [16, "mass", "oz", "lb", 1]]) {
        const result = math.convert(input, kind, from, to);
        assert.equal(result.ok, true); near(result.value, expected);
    }
});
test("temperature offsets, absolute zero and freezing point", () => {
    near(math.convert(32, "temperature", "F", "C").value, 0);
    near(math.convert(100, "temperature", "C", "F").value, 212);
    near(math.convert(-40, "temperature", "C", "F").value, -40);
    near(math.convert(-273.15, "temperature", "C", "K").value, 0);
    near(math.convert(-459.67, "temperature", "F", "K").value, 0);
    for (const [value, unit] of [[-1, "K"], [-273.16, "C"], [-459.68, "F"]])
        assert.equal(math.convert(value, "temperature", unit, "K").ok, false);
});
test("decimal data units differ from binary units", () => {
    assert.equal(math.convert(1, "data", "GB", "B").value, 1000000000);
    assert.equal(math.convert(1, "data", "GiB", "B").value, 1073741824);
    near(math.convert(1, "data", "GB", "MiB").value, 953.67431640625);
});
test("every pair in a category converts back to the original value", () => {
    for (const category of math.categories) for (const from of category.units) for (const to of category.units) {
        const outward = math.convert(40, category.id, from.id, to.id);
        assert.equal(outward.ok, true);
        const back = math.convert(outward.value, category.id, to.id, from.id);
        assert.equal(back.ok, true); near(back.value, 40);
    }
});
test("unknown or mismatched dimensions fail explicitly", () => {
    assert.equal(math.convert(1, "length", "m", "kg").ok, false);
    assert.equal(math.convert(1, "unknown", "m", "cm").ok, false);
});
test("extreme valid unit outputs remain finite and copyable", () => {
    const value = math.convert("1e12", "length", "km", "mm");
    assert.equal(value.ok, true); assert.equal(value.text, "1000000000000000000");
    assert.equal(math.format(-0), "0");
});
test("landscape and portrait resizing maintains the selected reference axis", () => {
    const width = math.resize(1920, 1080, 1280, "width");
    assert.equal(width.text, "1280 × 720"); assert.equal(width.ratio, "16:9"); assert.equal(width.rounded, false);
    const height = math.resize(9, 16, 1920, "height");
    assert.equal(height.text, "1080 × 1920");
});
test("fractional pixel results are marked and rounded once", () => {
    const result = math.resize(3, 2, 1000, "width");
    assert.equal(result.text, "1000 × 667"); assert.equal(result.rounded, true);
    assert.equal(result.exact, "666.666666667");
});
test("invalid ratio, zero result and oversized output cannot be copied", () => {
    for (const args of [[0, 2, 100, "width"], [3.5, 2, 100, "width"], [1, 2, 0, "height"],
        [10000000, 1, 1, "width"], [1, 10000000, 10000000, "width"], [1, 1, 10000001, "width"], [1, 1, 10, "depth"]])
        assert.equal(math.resize(...args).ok, false);
});
test("percentage, change and discount are distinct operations", () => {
    assert.equal(math.percent(200, 25, "part").value, 50);
    assert.equal(math.percent(200, 250, "change").value, 25);
    assert.equal(math.percent(200, 150, "change").value, -25);
    assert.equal(math.percent(200, 25, "discount").value, 150);
    assert.equal(math.percent(200, 100, "discount").value, 0);
});
test("percent rejects undefined baselines, invalid discounts and overflow", () => {
    for (const args of [[0, 10, "change"], [-100, 10, "change"], [100, 101, "discount"], [100, -1, "discount"],
        [-1, 10, "discount"], ["1e-308", "1e12", "change"], [1, 2, "unknown"]])
        assert.equal(math.percent(...args).ok, false);
});
test("three/six digit HEX and RGB normalize without accepting alpha or markup", () => {
    assert.equal(math.color("#aBc").hex, "#AABBCC");
    assert.equal(math.rgbColor(73, 50, 57).hex, "#493239");
    assert.equal(math.color("ffffff").rgbText, "rgb(255, 255, 255)");
    for (const value of ["#ffff", "#FFFFFFFF", "red", "<red>", "#ggg", null]) assert.equal(math.color(value), null);
    for (const values of [[-1, 2, 3], [256, 0, 0], [1.5, 2, 3], ["", 1, 2]]) assert.equal(math.rgbColor(...values), null);
});
test("HSL handles achromatic and primary colors", () => {
    assert.equal(math.color("#000").hslText, "hsl(0, 0%, 0%)");
    assert.equal(math.color("#fff").hslText, "hsl(0, 0%, 100%)");
    assert.equal(math.color("#f00").hslText, "hsl(0, 100%, 50%)");
    assert.equal(math.color("#0f0").hslText, "hsl(120, 100%, 50%)");
    assert.equal(math.color("#00f").hslText, "hsl(240, 100%, 50%)");
});
test("contrast is symmetric with exact black/white and identical endpoints", () => {
    assert.equal(math.contrast("#000", "#fff").value, 21);
    assert.equal(math.contrast("#fff", "#000").value, 21);
    assert.equal(math.contrast("#fff", "#fff").value, 1);
    assert.equal(math.contrast("#000", "#000").aa, false);
    assert.equal(math.contrast("#000", "#fff").aaa, true);
    assert.equal(math.contrast("broken", "#fff").ok, false);
});
test("AA classification never rounds a failing result up to 4.5", () => {
    const border = math.contrast("#777", "#fff");
    assert.ok(border.value < 4.5); assert.equal(border.aa, false); assert.equal(border.large, true);
    assert.equal(math.contrast("#767676", "#fff").aa, true);
});
console.log(`${count} calculation cases passed`);
