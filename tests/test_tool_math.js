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
test("nonzero decimal underflow is rejected while written and representable zero boundaries remain valid", () => {
    for (const value of ["1e-999", "-1e-999", "1e-324", "0.0001e-999", "−１e-９９９"])
        assert.equal(math.number(value), null, value);
    for (const value of ["0e-999", "0.000e999", "-0e-999", "0,000.000e-999"])
        assert.ok(math.number(value) === 0, value);
    assert.equal(math.number("5e-324"), Number.MIN_VALUE);
    assert.equal(math.number("-5e-324"), -Number.MIN_VALUE);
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
test("area, volume, speed and duration use the correct dimension and symbols", () => {
    for (const [input, kind, from, to, expected, symbol] of [
        [1, "area", "m2", "cm2", 10000, "cm²"],
        [1, "area", "m2", "mm2", 1000000, "mm²"],
        [1, "area", "km2", "ha", 100, "ha"],
        [1, "area", "ft2", "in2", 144, "in²"],
        [1, "volume", "L", "mL", 1000, "mL"],
        [1, "volume", "cm3", "mL", 1, "mL"],
        [1, "volume", "m3", "mm3", 1000000000, "mm³"],
        [1, "volume", "ft3", "L", 28.316846592, "L"],
        [36, "speed", "kmh", "ms", 10, "m/s"],
        [60, "speed", "mph", "kmh", 96.56064, "km/h"],
        [1, "speed", "kn", "kmh", 1.852, "km/h"],
        [1.5, "duration", "h", "min", 90, "분"],
        [1, "duration", "d", "s", 86400, "초"],
        [1, "duration", "s", "ms", 1000, "ms"],
        [1, "data", "KB", "B", 1000, "B"],
        [1, "data", "KiB", "B", 1024, "B"],
        [1, "data", "TB", "B", 1000000000000, "B"],
        [1, "data", "TiB", "GiB", 1024, "GiB"]
    ]) {
        const result = math.convert(input, kind, from, to);
        assert.equal(result.ok, true, kind + " " + from + " → " + to);
        near(result.value, expected);
        assert.equal(result.symbol, symbol);
        assert.ok(Number.isFinite(Number(result.copy)));
    }
    assert.equal(math.convert(1, "area", "m2", "m3").ok, false);
    assert.equal(math.convert(1, "volume", "L", "kg").ok, false);
    assert.equal(math.convert(1, "speed", "kmh", "km").ok, false);
    assert.equal(math.convert(1, "duration", "h", "day").ok, false);
});
test("yards, miles and weeks extend length and duration with exact factors", () => {
    for (const [input, kind, from, to, expected, symbol] of [
        [1, "length", "yd", "ft", 3, "ft"],
        [1, "length", "yd", "m", 0.9144, "m"],
        [1, "length", "mi", "m", 1609.344, "m"],
        [1, "length", "mi", "yd", 1760, "yd"],
        [1, "duration", "wk", "d", 7, "일"],
        [1, "duration", "wk", "s", 604800, "초"],
        [336, "duration", "h", "wk", 2, "주"]
    ]) {
        const result = math.convert(input, kind, from, to);
        assert.equal(result.ok, true, kind + " " + from + " → " + to);
        near(result.value, expected);
        assert.equal(result.symbol, symbol);
    }
    assert.equal(math.convert(1, "length", "mi", "m").copy, "1609.344");
    assert.equal(math.convert(1, "length", "mi", "kmh").ok, false);
    assert.equal(math.convert(1, "duration", "wk", "week").ok, false);
});
test("extreme finite values never display Infinity or NaN and remain copyable", () => {
    for (const input of ["5e-324", "-5e-324", "1e-323", "9.99e-309", "1e-308", "-1e-300"]) {
        const result = math.convert(input, "length", "mm", "mm");
        assert.equal(result.ok, true);
        assert.ok(!/Infinity|NaN/.test(result.text), result.text);
        assert.ok(result.text.includes("× 10"), result.text);
        assert.equal(Number(result.copy), Number(Number(input).toPrecision(12)));
    }
    assert.equal(math.format(Number.MIN_VALUE), "4.94065645841 × 10⁻³²⁴");
    assert.equal(math.format(-Number.MIN_VALUE), "-4.94065645841 × 10⁻³²⁴");
    assert.equal(math.format(9.999999999999e-20), "1 × 10⁻¹⁹");
});
test("every pair in a category converts back to the original value", () => {
    for (const category of math.categories) for (const from of category.units) for (const to of category.units) {
        // The new squared/cubed and terabyte units may produce a value
        // outside the documented input limit. Keep the round trip within it.
        const initial = from.scale / to.scale * 40 > 1e12 ? 0.01 : 40;
        const outward = math.convert(initial, category.id, from.id, to.id);
        assert.equal(outward.ok, true);
        const back = math.convert(outward.value, category.id, to.id, from.id);
        assert.equal(back.ok, true); near(back.value, initial);
    }
});
test("reverse conversion reuses the displayed copy value, including temperature and scientific notation", () => {
    for (const [input, kind, from, to, expected] of [
        ["25.4","length","mm","cm","2.54"],
        ["100","temperature","C","F","212"],
        ["32","temperature","F","C","0"],
        ["180","angle","deg","rad","3.14159265359"],
        ["1e-300","length","mm","km","1e-306"],
        ["5e-324","length","mm","cm",null]
    ]) {
        const reverse = math.reverseConversion(input,kind,from,to);
        if (expected === null) { assert.equal(reverse.ok,false); continue; }
        assert.equal(reverse.ok,true);
        assert.equal(reverse.input,expected);
        assert.equal(math.convert(reverse.input,kind,to,from).ok,true);
    }
});
test("reverse conversion never accepts identical units, invalid inputs or a result outside the input range", () => {
    for (const [input,kind,from,to] of [
        ["oops","length","mm","cm"], ["1","length","mm","mm"],
        ["1e12","length","km","mm"], ["-1","temperature","K","C"],
        ["1","unknown","mm","cm"], ["1","length","mm","kg"]
    ]) {
        const reverse = math.reverseConversion(input,kind,from,to);
        assert.equal(reverse.ok,false);
        assert.ok(reverse.error.length>0);
    }
    assert.equal(math.reverseConversion("1","data","TB","B").input,"1000000000000");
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
test("small unit conversions preserve representable values and report unrepresentable nonzero results", () => {
    assert.equal(math.convert("1e-999", "length", "m", "m").ok, false);
    assert.equal(math.convert("-1e-999", "temperature", "K", "K").ok, false);
    assert.equal(math.convert("0e-999", "length", "m", "m").value, 0);
    assert.equal(math.convert("5e-324", "length", "mm", "mm").value, Number.MIN_VALUE);
    assert.equal(math.convert("1e-320", "length", "mm", "km").ok, false);
    assert.equal(math.convert("-1e-320", "length", "mm", "km").ok, false);
    assert.equal(math.convert("1e-300", "length", "mm", "km").value, 1e-306);
    for (const unit of ["C", "F", "K"]) {
        assert.equal(math.convert("1e-13", "temperature", unit, unit).value, 1e-13);
        assert.equal(math.convert("5e-324", "temperature", unit, unit).value, Number.MIN_VALUE);
        assert.equal(math.convert(0, "temperature", unit, unit).value, 0);
    }
    assert.equal(math.convert(32, "temperature", "F", "C").value, 0);
    assert.equal(math.convert(273.15, "temperature", "K", "C").value, 0);
    assert.equal(math.convert(-273.15, "temperature", "C", "K").value, 0);
    assert.equal(math.convert(-459.67, "temperature", "F", "K").value, 0);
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
test("fit chooses the limiting axis and preserves the original ratio", () => {
    for (const [w,h,mw,mh,up,text,axis] of [
        [3840,2160,1024,1024,false,"1024 × 576","width"],
        [2160,3840,1024,1024,false,"576 × 1024","height"],
        [1920,1080,1280,720,false,"1280 × 720","width"],
        [640,480,1024,1024,false,"640 × 480","original"],
        [640,480,1024,1024,true,"1024 × 768","width"],
        [640,480,1000,600,true,"800 × 600","height"],
        [3,2,1000,1000,true,"1000 × 667","width"],
        [10000000,10000000,10000000,10000000,true,"10000000 × 10000000","width"],
        ["１,９２０","1080","1,280","720",false,"1280 × 720","width"],
    ]) {
        const result = math.fitSize(w,h,mw,mh,up);
        assert.equal(result.ok,true); assert.equal(result.text,text); assert.equal(result.limitingAxis,axis);
    }
    const rounded = math.fitSize(3,2,1000,1000,true);
    assert.equal(rounded.rounded,true);
    assert.equal(rounded.exact,"666.666666667");
    assert.equal(math.fitSize(320,240,640,480,false).scale,"100");
});
test("fit rejects invalid dimensions and impossible subpixel outputs", () => {
    for (const args of [[0,2,100,100,false],[2,0,100,100,false],[2,2,0,100,false],
        [2,2,100,0,false],[2,2,100.5,100,false],[2,2,100,10000001,false],
        [1,10000000,1,1,true],[10000000,1,1,1,false],["",2,100,100,true],
        [2,2,100,100,"true"]])
        assert.equal(math.fitSize(...args).ok,false);
});
test("fit never exceeds either bound, uses nearest pixel rounding and respects no-upscale", () => {
    for (const w of [1,2,3,7,63,1920,10000000])
        for (const h of [1,2,5,9,64,1080,10000000])
            for (const mw of [1,2,17,1024,10000000])
                for (const mh of [1,3,23,768,10000000])
                    for (const up of [false,true]) {
                        const scale = Math.min(mw/w,mh/h,up ? Infinity : 1);
                        const ew = Math.round(w*scale), eh = Math.round(h*scale);
                        const result = math.fitSize(w,h,mw,mh,up);
                        if (ew < 1 || eh < 1) { assert.equal(result.ok,false); continue; }
                        assert.equal(result.ok,true);
                        // At a floating-point half tie the independently computed
                        // scale can round one ULP lower than the exact integer ratio.
                        assert.ok(Math.abs(result.width-w*scale) <= 0.50000001);
                        assert.ok(Math.abs(result.height-h*scale) <= 0.50000001);
                        assert.ok(result.width <= mw && result.height <= mh);
                        if (!up) assert.ok(result.width <= w && result.height <= h);
                    }
});
test("pixel summary counts rounded dimensions, not the requested axis scale", () => {
    for (const [w,h,result,source,output,relative] of [
        [1920,1080,math.scaleSize(1920,1080,50),2073600,518400,"25%"],
        [1920,1080,math.scaleSize(1920,1080,125),2073600,3240000,"156.25%"],
        [3,5,math.scaleSize(3,5,50),15,6,"40%"],
        [3840,2160,math.fitSize(3840,2160,1024,1024,false),8294400,589824,"7.11%"],
        [1920,1080,math.centerCrop(1920,1080,1,1),2073600,1166400,"56.25%"],
        [10000000,10000000,math.resize(10000000,10000000,10000000,"width"),100000000000000,100000000000000,"100%"],
        [10000000,10000000,math.resize(10000000,10000000,1,"width"),100000000000000,1,"<0.01%"],
        [10000000,10000000,{ok:true,width:9999999,height:10000000},100000000000000,99999990000000,"<100%"],
        [9999999,10000000,{ok:true,width:10000000,height:10000000},99999990000000,100000000000000,">100%"]
    ]) {
        const info = math.pixelSummary(w,h,result);
        assert.equal(info.sourcePixels,source);
        assert.equal(info.outputPixels,output);
        assert.equal(info.relative,relative);
    }
    assert.equal(math.pixelSummary("１９２０","1,080",math.scaleSize(1920,1080,50)).text,"518,400 px · 원본 25%");
});
test("pixel summary rejects invalid source and invalid result", () => {
    const valid = {ok:true,width:1,height:1};
    for (const invalid of [0,-1,1.5,10000001,"",null,Infinity])
        assert.equal(math.pixelSummary(invalid,1,valid),null);
    for (const invalid of [null,{}, {ok:false,width:1,height:1},
        {ok:true,width:0,height:1},{ok:true,width:1,height:10000001},{ok:true,width:"1",height:1}])
        assert.equal(math.pixelSummary(1,1,invalid),null);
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
test("percent underflow cannot masquerade as a true zero result", () => {
    assert.equal(math.percent("1e-999", 25, "part").ok, false);
    assert.equal(math.percent("5e-324", 1, "part").ok, false);
    assert.equal(math.percent("-5e-324", 1, "part").ok, false);
    assert.equal(math.percent("5e-324", 50, "discount").ok, false);
    assert.equal(math.percent("5e-324", 100, "part").value, Number.MIN_VALUE);
    assert.ok(math.percent("1e-300", "1e-20", "part").value > 0);
    for (const args of [["0e-999", 25, "part"], [100, 0, "part"], [100, 100, "change"],
        [100, 100, "discount"], ["5e-324", 100, "discount"], [0, 25, "discount"]])
        assert.equal(math.percent(...args).value, 0);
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
test("editable HSL supports hue wrapping, decimal channels and achromatic endpoints", () => {
    for (const [h, s, l, expected] of [
        [0, 100, 50, "#FF0000"], [60, 100, 50, "#FFFF00"], [120, 100, 50, "#00FF00"],
        [180, 100, 50, "#00FFFF"], [240, 100, 50, "#0000FF"], [300, 100, 50, "#FF00FF"],
        [-120, 100, 50, "#0000FF"], [720, 100, 50, "#FF0000"], [480, 100, 50, "#00FF00"],
        [240, 50, 25, "#202060"], [60.5, 100, 50, "#FDFF00"], [42, 0, 50, "#808080"],
        [120, 100, 0, "#000000"], [120, 100, 100, "#FFFFFF"], ["−１２０", "１００", "５０", "#0000FF"]])
        assert.equal(math.hslColor(h, s, l).hex, expected);
});
test("HSL rejects incomplete or out-of-range input instead of silently clamping", () => {
    for (const values of [["", 50, 50], [null, 50, 50], ["NaN", 50, 50], ["1e13", 50, 50],
        [0, -1, 50], [0, 100.1, 50], [0, "", 50], [0, 50, -1], [0, 50, 100.1], [0, 50, Infinity]])
        assert.equal(math.hslColor(...values), null);
});
test("numeric and copied HSL both preserve the original 8-bit color across conversions", () => {
    const sample = math.color("#123456");
    assert.equal(sample.hslText, "hsl(210, 65.385%, 20.392%)");
    assert.ok(!Number.isInteger(sample.hsl[1]) && !Number.isInteger(sample.hsl[2]));
    // Uneven samples cover near-black/white, grey and neighboring 8-bit values.
    const channels = [0, 1, 17, 42, 63, 85, 127, 128, 170, 211, 254, 255];
    for (const r of channels) for (const g of channels) for (const b of channels) {
        const original = math.rgbColor(r, g, b);
        assert.equal(math.hslColor(...original.hsl).hex, original.hex);
        const copied = original.hslText.match(/^hsl\(([^,]+), ([^%]+)%, ([^%]+)%\)$/);
        assert.ok(copied);
        assert.equal(math.hslColor(...copied.slice(1)).hex, original.hex, original.hslText);
    }
});
test("RGBA explicitly includes percentage opacity without changing the source RGB", () => {
    assert.equal(math.rgba("#493239", "25.5").text, "rgba(73, 50, 57, 0.255)");
    assert.equal(math.rgba("#123456", 0).text, "rgba(18, 52, 86, 0)");
    assert.equal(math.rgba("#123456", 100).text, "rgba(18, 52, 86, 1)");
    for (const value of ["", -1, 100.1, "50%", "Infinity", null, undefined]) {
        assert.equal(math.rgba("#123456", value).ok, false);
        if (value !== undefined) assert.equal(math.contrast("#123456", "#fff", value).ok, false);
    }
    assert.equal(math.rgba("#12345678", 50).ok, false);
    assert.equal(math.contrast("#123456", "#fff8", 50).ok, false);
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
test("opacity composes on the background before luminance without rounding its channels", () => {
    const clear = math.contrast("#123456", "#fedcba", 0);
    assert.equal(clear.value, 1); assert.equal(clear.compositeHex, "#FEDCBA");
    const opaque = math.contrast("#123456", "#fedcba", 100);
    assert.equal(opaque.value, math.contrast("#123456", "#fedcba").value);
    assert.equal(opaque.compositeHex, "#123456");
    const halfBlack = math.contrast("#000", "#fff", 50);
    near(halfBlack.value, 3.976653024912438);
    assert.equal(halfBlack.compositeRgb.join(","), "127.5,127.5,127.5");
    assert.equal(halfBlack.compositeHex, "#808080");
    assert.notEqual(halfBlack.value, math.contrast(halfBlack.compositeHex, "#fff").value);
    const tint = math.contrast("#0f0", "#00f", 25);
    assert.equal(tint.compositeRgb.join(","), "0,63.75,191.25");
    assert.equal(tint.compositeHex, "#0040BF");
});
test("normalized and linear sRGB are distinct, bounded and round-trip all byte channels", () => {
    const gray = math.colorChannels("#808080");
    assert.equal(gray.ok,true);
    assert.equal(gray.srgbText,"0.50196078, 0.50196078, 0.50196078");
    assert.equal(gray.linearText,"0.21586050, 0.21586050, 0.21586050");
    assert.equal(math.colorChannels("#000").linearText,"0.00000000, 0.00000000, 0.00000000");
    assert.equal(math.colorChannels("#fff").srgbText,"1.00000000, 1.00000000, 1.00000000");
    assert.equal(math.colorChannels("#ff0000").linearText,"1.00000000, 0.00000000, 0.00000000");
    for (const invalid of ["","#12345678","oops",null,{},256,"rgb(18, 52, 86)"])
        assert.equal(math.colorChannels(invalid).ok,false);
    let previous = -1;
    for (let byte=0;byte<=255;byte++) {
        const channels = math.colorChannels(math.rgbColor(byte,byte,byte).hex);
        const srgb = Number(channels.srgbText.split(", ")[0]);
        const linear = Number(channels.linearText.split(", ")[0]);
        near(srgb,byte/255,5.1e-9);
        const reference = byte <= 10 ? byte/(255*12.92) : ((byte/255+0.055)/1.055)**2.4;
        near(linear,reference,5.1e-9);
        assert.ok(linear>previous);
        previous=linear;
        const encoded = linear<=0.0031308 ? linear*12.92 : 1.055*linear**(1/2.4)-0.055;
        assert.equal(Math.round(encoded*255),byte);
        assert.equal(Math.round(srgb*255),byte);
        near(math.luminance([byte,byte,byte]),reference);
    }
    const color=math.colorChannels("#123456");
    assert.equal(color.srgbText,"0.07058824, 0.20392157, 0.33725490");
    assert.ok(color.linear[0]<color.linear[1] && color.linear[1]<color.linear[2]);
});
test("rounded contrast boundaries disclose why the displayed target still fails", () => {
    for (const [hex, threshold, classification, display] of [
        ["#0BA980", 3, "large", "3.00:1"], ["#008580", 4.5, "aa", "4.50:1"], ["#0C6080", 7, "aaa", "7.00:1"]]) {
        const result = math.contrast(hex, "#fff");
        assert.equal(result.text, display); assert.equal(result[classification], false);
        assert.equal(result.roundedBoundary, threshold);
    }
    assert.equal(math.contrast("#777", "#fff").roundedBoundary, 0);
    assert.equal(math.contrast("#000", "#fff").roundedBoundary, 0);
});
test("AA suggestion corrects the exact threshold and leaves passing colors unchanged", () => {
    assert.equal(math.suggestContrast("#777", "#fff", 100).hex, "#767676");
    assert.equal(math.suggestContrast("#008580", "#fff", 100).hex, "#00847F");
    const valid = math.suggestContrast("#888", "#000", 100);
    assert.equal(valid.changed, false); assert.equal(valid.hex, "#888888");
    for (const args of [["#000", "#fff", 50], ["#123456", "#fedcba", 0],
        ["oops", "#fff", 100], ["#000", "oops", 100], ["#000", "#fff", 101]])
        assert.equal(math.suggestContrast(...args).ok, false);
});
test("AA suggestion agrees with exhaustive two-path search at the same opacity", () => {
    const palette = ["#000", "#fff", "#777", "#008580", "#FF8888", "#123456", "#FEDCBA", "#808080"];
    for (const front of palette) for (const back of palette) for (const opacity of [0, 50, 80, 100]) {
        const original = math.color(front);
        const suggestion = math.suggestContrast(front, back, opacity);
        if (math.contrast(front, back, opacity).aa) {
            assert.equal(suggestion.changed, false);
            assert.equal(suggestion.hex, original.hex);
            continue;
        }
        let best = null;
        for (const end of [0, 255]) for (let step = 1; step <= 255; step++) {
            const shade = math.rgbColor(...original.rgb.map(channel => Math.round(channel + (end - channel) * step / 255)));
            if (!math.contrast(shade.hex, back, opacity).aa) continue;
            const distance = shade.rgb.reduce((sum, channel, i) => sum + (channel - original.rgb[i]) ** 2, 0);
            if (!best || distance < best.distance) best = {hex: shade.hex, distance};
            break;
        }
        assert.equal(suggestion.ok, !!best, [front, back, opacity].join(" "));
        if (best) {
            assert.equal(suggestion.hex, best.hex);
            assert.equal(suggestion.changed, true);
            assert.ok(math.contrast(suggestion.hex, back, opacity).aa);
            assert.equal(math.hslColor(...math.color(suggestion.hex).hsl.map(math.format)).hex, suggestion.hex);
        }
    }
});
test("resize reports a readable scale percentage", () => {
    assert.equal(math.resize("1920", "1080", "1280", "width").scale, "66.67");
    assert.equal(math.resize("100", "100", "250", "width").scale, "250");
});
test("input errors name the actual problem in one short sentence", () => {
    assert.equal(math.convert("", "length", "m", "cm").error, "값을 입력하세요.");
    assert.equal(math.convert("  ", "length", "m", "cm").error, "값을 입력하세요.");
    assert.ok(math.convert("abc", "length", "m", "cm").error.startsWith("숫자를 확인하세요."));
    assert.equal(math.percent("", "10", "part").error, "값을 입력하세요.");
    assert.ok(math.percent("10", "x", "part").error.startsWith("숫자를 확인하세요."));
});
test("results are written out in plain digits with the unit symbols the pickers show (P20, P24)", () => {
    assert.equal(math.format(1e-7), "0.0000001");
    assert.equal(math.format(123456789012345), "123456789012345");
    assert.equal(math.format(1.073741824e21), "1073741824000000000000");
    assert.equal(math.format(1 / 3), "0.333333333333");
    assert.ok(!/e/.test(math.format(3.33333333333e-8)));
    assert.equal(math.format(-2.5e-20), "-2.5 × 10⁻²⁰");
    assert.equal(math.copy(-2.5e-20), "-2.5e-20");
    assert.equal(math.convert("1", "angle", "rad", "deg").symbol, "°");
    assert.equal(math.convert("0", "temperature", "C", "F").symbol, "°F");
    assert.equal(math.convert("0", "temperature", "C", "F").text, "32");
    assert.equal(math.convert("1", "angle", "rad", "turn").symbol, "회전");
    assert.equal(math.convert("1", "length", "m", "cm").symbol, "cm");
    assert.equal(math.convert("1e12", "data", "GiB", "B").text, "1073741824000000000000");
});
test("HSL fields accept the degree and percent signs they are labelled with (P21)", () => {
    assert.equal(math.hslColor("120°", "50%", "50%").hex, math.hslColor("120", "50", "50").hex);
    assert.equal(math.hslColor("120deg", " 50 %", "50％").hex, math.hslColor("120", "50", "50").hex);
    assert.equal(math.hslColor("120%", "50", "50"), null);
});
test("direct percentage scales both original pixel axes and reports rounding", () => {
    for (const [w,h,scale,text,ratio,rounded] of [
        [1920,1080,50,"960 × 540","16:9",false],
        [3840,2160,25,"960 × 540","16:9",false],
        [1080,1920,125,"1350 × 2400","9:16",false],
        [3,5,50,"2 × 3","3:5",true],
        [3,5,33.3,"1 × 2","3:5",true],
        [1,1,50,"1 × 1","1:1",true],
        ["１,９２０","1080","１２．５％","240 × 135","16:9",false],
        [10000000,10000000,100,"10000000 × 10000000","1:1",false],
        [10000000,10000000,0.00001,"1 × 1","1:1",false]
    ]) {
        const result = math.scaleSize(w,h,scale);
        assert.equal(result.ok,true, String(scale));
        assert.equal(result.text,text);
        assert.equal(result.ratio,ratio);
        assert.equal(result.rounded,rounded);
    }
    assert.equal(math.scaleSize(3,5,50).exact,"1.5 × 2.5");
    // A decimal percentage whose exact product ends in .5 must round up, as
    // the detail line says; the float product falls just below it.
    for (const [w,scale,expected] of [[125,129.2,162],[375,9.2,35],[250,128.2,321]]) {
        const result = math.scaleSize(w,w,scale);
        assert.equal(result.width,expected,w + " × " + scale + "%");
        assert.equal(result.height,expected);
    }
    assert.equal(math.scaleSize(125,125,129.2).exact,"161.5 × 161.5");
    assert.equal(math.scaleSize(1080,1920,125).scale,"125");
    assert.equal(math.scaleSize(10000000,10000000,0.00001).scale,"0.00001");
});
test("direct percentage rejects invalid dimensions, nonpositive and out-of-range results", () => {
    for (const args of [[0,1,50],[1,1,49],[1,1,0],[1,1,-1],[1,1,""],[1,1,"25%%"],
        [1,1,"1e-999"],[1,1,"Infinity"],[10000000,1,101],[1,10000000,101],
        [1.5,2,100],[10000001,1,50],[1,1,1000000001]]) {
        assert.equal(math.scaleSize(...args).ok,false,String(args));
    }
});
test("percentage scaling uses the original dimensions, without intermediate axis rounding", () => {
    const result = math.scaleSize(3,100,50);
    assert.equal(result.ok,true);
    assert.equal(result.text,"2 × 50");
    assert.equal(result.exact,"1.5 × 50");
});
test("opaque color codes can be pasted from all three copied formats", () => {
    for (const hex of ["#123456", "#000000", "#FFFFFF", "#FF0000", "#008580", "#AABBCC"]) {
        const source = math.color(hex);
        for (const code of [source.hex, source.rgbText, source.hslText]) {
            assert.equal(math.colorCode(code).hex, hex, code);
        }
    }
    assert.equal(math.colorCode(" RGB( 73 50 57 ) ").hex, "#493239");
    assert.equal(math.colorCode("hsl(-120deg 100% 50%)").hex, "#0000FF");
    assert.equal(math.colorCode("＃ＡＢＣ").hex, "#AABBCC");
    assert.equal(math.colorCode("hsl(360, 100%, 50%)").hex, "#FF0000");
});
test("color code input rejects alpha, malformed or unsupported CSS, never silently clamps", () => {
    for (const code of ["rgba(0, 0, 0, .5)", "rgb(0 0 0 / 50%)", "#0008", "#12345678",
        "hsla(0, 100%, 50%, .5)", "hsl(0 100% 50% / 1)", "rgb(256, 0, 0)",
        "rgb(-1, 0, 0)", "rgb(1.5, 0, 0)", "rgb(1, 2 3)", "rgb(1,2,3,)",
        "rgb(1,,3)", "rgb(1, 2, 3) extra", "rgb(1%, 2%, 3%)", "hsl(120, 50, 50)",
        "hsl(0, 101%, 50%)", "hsl(0, 0%, -1%)", "hsl(calc(1), 50%, 50%)",
        "transparent", "red", "url(file:///tmp/a)", "", null, {}, " ".repeat(96) + "#fff"]) {
        assert.equal(math.colorCode(code), null, String(code));
    }
    // The lower-level strict HEX parser keeps its existing contract.
    assert.equal(math.color("rgb(1, 2, 3)"), null);
});

test("center crop returns the largest exact integer ratio rectangle without resizing", () => {
    const cases = [
        [1920,1080,1,1,1080,1080,420,0,420,0],
        [1920,1080,9,16,603,1072,658,4,659,4],
        [3840,2160,16,9,3840,2160,0,0,0,0],
        [1080,1920,16,9,1072,603,4,658,4,659],
        [1001,1000,4,4,1000,1000,0,0,1,0],
        [101,100,8,6,100,75,0,12,1,13],
        [10000000,10000000,10000000,10000000,10000000,10000000,0,0,0,0]
    ];
    for (const [w,h,rw,rh,cw,ch,l,t,r,b] of cases) {
        const crop = math.centerCrop(w,h,rw,rh);
        assert.equal(crop.ok,true);
        assert.deepEqual([crop.width,crop.height,crop.left,crop.top,crop.right,crop.bottom],[cw,ch,l,t,r,b]);
        assert.equal(crop.width*rh,crop.height*rw);
        assert.equal(crop.left+crop.width+crop.right,w);
        assert.equal(crop.top+crop.height+crop.bottom,h);
        assert.ok(Math.abs(crop.left-crop.right)<=1 && Math.abs(crop.top-crop.bottom)<=1);
        assert.ok(crop.width+rw/gcdForTest(rw,rh)>w || crop.height+rh/gcdForTest(rw,rh)>h);
    }
    function gcdForTest(a,b) { return b ? gcdForTest(b,a%b) : a; }
    assert.equal(math.centerCrop("１，９２０","1080","16","9").text,"1920 × 1080");
    assert.equal(math.centerCrop(1920,1080,1920,1080).ratio,"16:9");
    for (const args of [[0,1080,1,1],[1920,1080,0,1],[1920,1080,1.5,1],[1920,1080,10000001,1],[3,3,16,9],[1,1,2,3],["bad",1080,1,1],[10000001,100,1,1]])
        assert.equal(math.centerCrop(...args).ok,false);
});
test("center crop invariants for small dimensions and aspect ratios", () => {
    for (let w=1;w<=16;w++) for(let h=1;h<=16;h++)
        for(let a=1;a<=8;a++) for(let b=1;b<=8;b++) {
            const c=math.centerCrop(w,h,a,b);
            let best=0;
            for(let x=1;x<=w;x++) if(x*b%a===0 && x*b/a<=h) best=x;
            assert.equal(c.ok,best>0);
            if(!best) continue;
            assert.equal(c.width,best);
            assert.equal(c.height,best*b/a);
            assert.equal(c.left+c.width+c.right,w);
            assert.equal(c.top+c.height+c.bottom,h);
            assert.ok(Math.abs(c.left-c.right)<=1 && Math.abs(c.top-c.bottom)<=1);
        }
});


test("data transfer rates distinguish bits, bytes, decimal and binary prefixes", () => {
    for (const [input, from, to, expected] of [
        [100,"Mbps","MB/s",12.5], [1,"Gbps","MB/s",125],
        [8,"bps","B/s",1], [1,"kbps","B/s",125],
        [1,"MB/s","Mbps",8], [1,"GB/s","Gbps",8],
        [1,"KiB/s","B/s",1024], [1,"MiB/s","Mbps",8.388608],
        [1,"GiB/s","MiB/s",1024], [0,"Mbps","MB/s",0]
    ]) {
        const result = math.convert(input,"data-rate",from,to);
        assert.equal(result.ok,true,from+" → "+to);
        near(result.value,expected);
        assert.equal(result.symbol,to);
    }
    assert.equal(math.convert("１００","data-rate","Mbps","MB/s").copy,"12.5");
    assert.equal(math.reverseConversion("100","data-rate","Mbps","MB/s").input,"12.5");
    assert.equal(math.convert(1,"data-rate","MB","MB/s").ok,false);
    assert.equal(math.convert(1,"data","Mbps","MB").ok,false);
    assert.equal(math.convert("5e-324","data-rate","bps","Gbps").ok,false);
});


test("transfer planning shares SI and binary units and applies explicit efficiency", () => {
    let r = math.transferPlan("1", "GB", "100", "Mbps", "100", "time", "60", "s");
    assert.equal(r.ok, true); near(r.seconds,80); assert.equal(r.text,"1분 20초");
    r = math.transferPlan("1", "GiB", "1", "MiB/s", "80", "time", "60", "s");
    near(r.seconds,1280); assert.equal(r.text,"21분 20초");
    r = math.transferPlan("10", "GB", "100", "Mbps", "100", "rate", "2", "min");
    near(r.megabits,666.6666666666666); assert.equal(r.unit,"Mbps");
    r = math.transferPlan("1", "B", "1", "GB/s", "100", "time", "1", "s");
    assert.equal(r.text,"1초 미만");
});
test("transfer planning rejects invalid active fields and does not depend on inactive fields", () => {
    assert.equal(math.transferPlan("1","GB","0","Mbps","100","time","bad","bad").ok,false);
    assert.equal(math.transferPlan("1","GB","1","Mbps","0","time","1","s").ok,false);
    assert.equal(math.transferPlan("1","GB","1","Mbps","101","time","1","s").ok,false);
    assert.equal(math.transferPlan("0","GB","1","Mbps","100","time","1","s").ok,false);
    assert.equal(math.transferPlan("1","s","1","Mbps","100","time","1","s").ok,false);
    assert.equal(math.transferPlan("1","GB","bad","bad","100","rate","0","s").ok,false);
    assert.equal(math.transferPlan("1","GB","bad","bad","100","rate","1","min").ok,true);
    assert.equal(math.transferPlan("1","GB","100","Mbps","100","time","bad","bad").ok,true);
    assert.equal(math.transferPlan("1e12","TiB","1e-300","bps","1","time","1","s").ok,false);
});
test("AA shade search does not generate display colors for intermediate probes", () => {
    const original = math.color;
    let calls = 0;
    math.color = (...args) => { calls++; return original(...args); };
    try {
        const result = math.suggestContrast("#888", "#999", 100);
        assert.equal(result.hex, "#323232");
        assert.equal(result.distance, 22188);
        assert.equal(result.value, 4.500178632541663);
        assert.ok(calls <= 9, String(calls));
    } finally {
        math.color = original;
    }
});
test("AA shade search keeps the same minimum path step with fractional alpha", () => {
    for (const foreground of ["#888", "#a682bf", "#000", "#fff", "#efaa11"])
        for (const background of ["#999", "#abc", "#112233", "#fff", "#000"])
            for (const opacity of [0, 10.5, 49.99, 75, 100, undefined]) {
                const current = math.contrast(foreground, background, opacity);
                const actual = math.suggestContrast(foreground, background, opacity);
                const source = math.color(foreground);
                if (current.aa) {
                    assert.equal(actual.changed, false);
                    assert.equal(actual.hex, source.hex);
                    assert.equal(actual.value, current.value);
                    continue;
                }
                let best = null;
                for (const endpoint of [0, 255]) {
                    for (let step=1; step<=255; step++) {
                        const shade = math.rgbColor(...source.rgb.map(c => Math.round(c+(endpoint-c)*step/255)));
                        const result = math.contrast(shade.hex, background, opacity);
                        if (!result.aa) continue;
                        const distance = shade.rgb.reduce((sum,c,i)=>sum+Math.pow(c-source.rgb[i],2),0);
                        if (!best || distance < best.distance) best = {hex:shade.hex, value:result.value, distance};
                        break;
                    }
                }
                assert.equal(actual.ok, !!best);
                if (best) {
                    assert.equal(actual.hex, best.hex);
                    assert.equal(actual.distance, best.distance);
                    assert.equal(actual.value, best.value);
                }
            }
});
console.log(`${count} calculation cases passed`);
