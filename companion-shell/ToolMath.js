// SPDX-License-Identifier: MIT
// Offline calculations shared by the touch tools and their regression tests.
.pragma library

var categories = [
    {id: "length", label: "길이", units: [
        {id: "mm", label: "mm · 밀리미터", scale: 0.001},
        {id: "cm", label: "cm · 센티미터", scale: 0.01},
        {id: "m", label: "m · 미터", scale: 1},
        {id: "km", label: "km · 킬로미터", scale: 1000},
        {id: "in", label: "in · 인치", scale: 0.0254},
        {id: "ft", label: "ft · 피트", scale: 0.3048},
        {id: "yd", label: "yd · 야드", scale: 0.9144},
        {id: "mi", label: "mi · 마일", scale: 1609.344}
    ]},
    {id: "angle", label: "각도", units: [
        {id: "deg", symbol: "°", label: "° · 도", scale: Math.PI / 180},
        {id: "rad", label: "rad · 라디안", scale: 1},
        {id: "turn", symbol: "회전", label: "회전", scale: 2 * Math.PI}
    ]},
    {id: "mass", label: "질량", units: [
        {id: "g", label: "g · 그램", scale: 0.001},
        {id: "kg", label: "kg · 킬로그램", scale: 1},
        {id: "oz", label: "oz · 온스", scale: 0.028349523125},
        {id: "lb", label: "lb · 파운드", scale: 0.45359237}
    ]},
    {id: "temperature", label: "온도", units: [
        {id: "C", symbol: "°C", label: "°C · 섭씨", scale: 1, offset: 273.15},
        {id: "F", symbol: "°F", label: "°F · 화씨", scale: 5 / 9, offset: 459.67},
        {id: "K", label: "K · 켈빈", scale: 1, offset: 0}
    ]},
    {id: "data", label: "데이터 용량", units: [
        {id: "B", label: "B · 바이트", scale: 1},
        {id: "MB", label: "MB · 1000² B", scale: 1000000},
        {id: "GB", label: "GB · 1000³ B", scale: 1000000000},
        {id: "MiB", label: "MiB · 1024² B", scale: 1048576},
        {id: "GiB", label: "GiB · 1024³ B", scale: 1073741824},
        {id: "KB", label: "KB · 1000 B", scale: 1000},
        {id: "KiB", label: "KiB · 1024 B", scale: 1024},
        {id: "TB", label: "TB · 1000⁴ B", scale: 1000000000000},
        {id: "TiB", label: "TiB · 1024⁴ B", scale: 1099511627776}
    ]},
    {id: "area", label: "면적", units: [
        {id: "m2", symbol: "m²", label: "m² · 제곱미터", scale: 1},
        {id: "cm2", symbol: "cm²", label: "cm² · 제곱센티미터", scale: 0.0001},
        {id: "mm2", symbol: "mm²", label: "mm² · 제곱밀리미터", scale: 0.000001},
        {id: "km2", symbol: "km²", label: "km² · 제곱킬로미터", scale: 1000000},
        {id: "ha", label: "ha · 헥타르", scale: 10000},
        {id: "in2", symbol: "in²", label: "in² · 제곱인치", scale: 0.00064516},
        {id: "ft2", symbol: "ft²", label: "ft² · 제곱피트", scale: 0.09290304}
    ]},
    {id: "volume", label: "부피", units: [
        {id: "L", label: "L · 리터", scale: 0.001},
        {id: "mL", label: "mL · 밀리리터", scale: 0.000001},
        {id: "m3", symbol: "m³", label: "m³ · 세제곱미터", scale: 1},
        {id: "cm3", symbol: "cm³", label: "cm³ · 세제곱센티미터", scale: 0.000001},
        {id: "mm3", symbol: "mm³", label: "mm³ · 세제곱밀리미터", scale: 0.000000001},
        {id: "in3", symbol: "in³", label: "in³ · 세제곱인치", scale: 0.000016387064},
        {id: "ft3", symbol: "ft³", label: "ft³ · 세제곱피트", scale: 0.028316846592}
    ]},
    {id: "speed", label: "속도", units: [
        {id: "kmh", symbol: "km/h", label: "km/h · 킬로미터 매시", scale: 1000 / 3600},
        {id: "ms", symbol: "m/s", label: "m/s · 미터 매초", scale: 1},
        {id: "mph", label: "mph · 마일 매시", scale: 1609.344 / 3600},
        {id: "kn", label: "kn · 노트", scale: 1852 / 3600}
    ]},
    {id: "duration", label: "시간", units: [
        {id: "h", symbol: "시간", label: "h · 시간", scale: 3600},
        {id: "min", symbol: "분", label: "min · 분", scale: 60},
        {id: "s", symbol: "초", label: "s · 초", scale: 1},
        {id: "ms", label: "ms · 밀리초", scale: 0.001},
        {id: "d", symbol: "일", label: "d · 일 (24시간)", scale: 86400},
        {id: "wk", symbol: "주", label: "wk · 주 (7일)", scale: 604800}
    ]},
    // Bytes per second as the base: one byte is eight bits.
    {id: "data-rate", label: "데이터 전송 속도", units: [
        {id: "Mbps", label: "Mbps · 메가비트/초", scale: 125000},
        {id: "MB/s", label: "MB/s · 메가바이트/초", scale: 1000000},
        {id: "bps", label: "bps · 비트/초", scale: 0.125},
        {id: "kbps", label: "kbps · 킬로비트/초", scale: 125},
        {id: "Gbps", label: "Gbps · 기가비트/초", scale: 125000000},
        {id: "B/s", label: "B/s · 바이트/초", scale: 1},
        {id: "KB/s", label: "KB/s · 1000 B/s", scale: 1000},
        {id: "GB/s", label: "GB/s · 1000³ B/s", scale: 1000000000},
        {id: "KiB/s", label: "KiB/s · 1024 B/s", scale: 1024},
        {id: "MiB/s", label: "MiB/s · 1024² B/s", scale: 1048576},
        {id: "GiB/s", label: "GiB/s · 1024³ B/s", scale: 1073741824}
    ]}
];

function failure(message) { return {ok: false, error: message}; }

function number(text) {
    if (typeof text !== "string" && typeof text !== "number") return null;
    var s = String(text).normalize("NFKC").trim().replace(/−/g, "-");
    // A comma is a thousands separator, never a decimal separator. Reject 1,2.
    if (!/^[+-]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d{1,3})?$/.test(s)) return null;
    var n = Number(s.replace(/,/g, ""));
    // A nonzero decimal must not silently become zero through underflow.
    // Inspect only the mantissa: 0e-999 and -0.000e999 are still valid zeroes.
    if (n === 0 && /[1-9]/.test(s.split(/[eE]/)[0])) return null;
    return Number.isFinite(n) && Math.abs(n) <= 1e12 ? n : null;
}

// Short, specific messages: what is wrong with this input, not the whole grammar.
function numberError(text) {
    if (String(text === undefined || text === null ? "" : text).trim() === "") return "값을 입력하세요.";
    return "숫자를 확인하세요. 절댓값 1조까지 계산합니다.";
}

var superscripts = {"-": "\u207b", "0": "\u2070", "1": "\u00b9", "2": "\u00b2", "3": "\u00b3", "4": "\u2074",
                    "5": "\u2075", "6": "\u2076", "7": "\u2077", "8": "\u2078", "9": "\u2079"};
// Plain digits, never "1e-7" or "1.07e+21". Whole numbers keep every digit
// (up to 2^53); fractions keep 12 significant digits. Only values too small
// to write out (below 1e-15) use "× 10⁻ⁿ"; copy() gives them in JS notation.
function format(n) {
    if (!Number.isFinite(n)) return "";
    if (n === 0) return "0";
    var abs = Math.abs(n);
    if (Number.isInteger(n) && abs <= 9007199254740991) return String(n);
    var rounded = Number(n.toPrecision(12));
    var text = String(rounded);
    if (!/e/.test(text)) return text;
    if (abs >= 1) {
        // 1.07374182400e+21 -> 1073741824000000000000 (no BigInt in every JS engine the shell uses).
        var parts = Math.abs(rounded).toExponential(11).split("e");
        var digits = parts[0].replace(".", ""), places = Number(parts[1]) + 1;
        return (rounded < 0 ? "-" : "") + digits + "0".repeat(Math.max(0, places - digits.length));
    }
    if (abs >= 1e-15) return rounded.toFixed(12 - Math.floor(Math.log10(abs)) - 1).replace(/0+$/, "");
    // The exponent of a subnormal may be -324, for which 10^exponent
    // underflows to zero. Decompose the number directly instead of dividing.
    var scientific = n.toExponential(11).split("e");
    var mantissa = Number(scientific[0]), exponent = Number(scientific[1]);
    return String(mantissa) + " × 10" + String(exponent).split("").map(function (c) { return superscripts[c]; }).join("");
}
// The same value as text other programs read back.
function copy(n) {
    var text = format(n);
    return text.indexOf("×") >= 0 ? String(Number(n.toPrecision(12))) : text;
}

function convert(text, categoryId, fromId, toId) {
    var value = number(text);
    if (value === null) return failure(numberError(text));
    var category = categories.find(function(c) { return c.id === categoryId; });
    if (!category) return failure("변환할 종류를 선택하세요.");
    var from = category.units.find(function(u) { return u.id === fromId; });
    var to = category.units.find(function(u) { return u.id === toId; });
    if (!from || !to) return failure("같은 종류의 단위를 선택하세요.");
    var result;
    if (categoryId === "temperature") {
        var base = (value + (from.offset || 0)) * from.scale;
        if (base < 0) return failure("절대 영도보다 낮은 온도는 변환할 수 없습니다.");
        result = from.id === to.id ? value : base / to.scale - (to.offset || 0);
        // Correct cancellation at this known zero without erasing every small
        // temperature, including a legitimate 1e-13 K → K identity conversion.
        if (from.id === "F" && to.id === "C" && value === 32) result = 0;
    } else {
        // Apply the ratio once: converting via the base unit can underflow even
        // when the final result is representable (e.g. 5e-324 mm → mm).
        result = value * (from.scale / to.scale);
        if (value !== 0 && result === 0) return failure("결과가 표현 가능한 숫자 범위보다 작습니다.");
    }
    if (!Number.isFinite(result)) return failure("결과가 계산 가능한 범위를 벗어났습니다.");
    return {ok: true, value: result, text: format(result), copy: copy(result), unit: to.id, symbol: to.symbol || to.id};
}

// Reuse the same value the user sees and copies, not extra invisible digits.
// A valid output need not be a valid input (the input range is bounded).
function reverseConversion(text, categoryId, fromId, toId) {
    if (fromId === toId) return failure("서로 다른 단위를 선택하세요.");
    const outward = convert(text, categoryId, fromId, toId);
    if (!outward.ok) return outward;
    if (number(outward.copy) === null)
        return failure("결과가 입력 가능한 숫자 범위를 벗어났습니다.");
    const backward = convert(outward.copy, categoryId, toId, fromId);
    if (!backward.ok) return backward;
    return {ok: true, input: outward.copy};
}

function gcd(a, b) { while (b) { var rest = a % b; a = b; b = rest; } return a; }

function resize(widthText, heightText, targetText, axis) {
    var width = number(widthText), height = number(heightText), target = number(targetText);
    if (![width, height, target].every(function(n) { return n !== null && Number.isInteger(n) && n >= 1 && n <= 10000000; }))
        return failure("크기는 1~10,000,000 사이의 정수로 입력하세요.");
    if (axis !== "width" && axis !== "height") return failure("기준 축을 선택하세요.");
    var exact = axis === "width" ? target * height / width : target * width / height;
    if (exact < 0.5 || exact > 10000000) return failure("계산된 크기가 1~10,000,000 px 범위를 벗어납니다.");
    var rounded = Math.round(exact);
    var w = axis === "width" ? target : rounded, h = axis === "height" ? target : rounded;
    var divisor = gcd(width, height);
    return {ok: true, width: w, height: h, text: w + " × " + h,
            ratio: width / divisor + ":" + height / divisor,
            exact: format(exact), rounded: Math.abs(exact - rounded) > 1e-9,
            // A display percentage: 66.67%, not 66.6666666667%.
            scale: format(Math.round(target / (axis === "width" ? width : height) * 10000) / 100)};
}

// Scale both original axes independently. Rounding one axis first and then
// resizing from it changes the requested percentage, especially for small sizes.
function scaleSize(widthText, heightText, scaleText) {
    var width = number(widthText), height = number(heightText);
    if (![width, height].every(function(n) { return n !== null && Number.isInteger(n) && n >= 1 && n <= 10000000; }))
        return failure("크기는 1~10,000,000 사이의 정수로 입력하세요.");
    var percentage = number(unitless(scaleText, /%$/));
    if (percentage === null || percentage <= 0)
        return failure("배율은 0보다 큰 숫자로 입력하세요.");
    // A decimal percentage leaves a product such as 161.49999999999997 for
    // an exact 161.5. Settle it at the 12 digits format() shows, so rounding
    // and the range check agree with the value the user reads.
    function settled(n) { return Number((n * percentage / 100).toPrecision(12)); }
    var exactW = settled(width), exactH = settled(height);
    if (![exactW, exactH].every(function(n) { return n >= 0.5 && n <= 10000000; }))
        return failure("계산된 크기가 1~10,000,000 px 범위를 벗어납니다.");
    var w = Math.round(exactW), h = Math.round(exactH), divisor = gcd(width, height);
    return {ok: true, width: w, height: h, text: w + " × " + h,
            ratio: width / divisor + ":" + height / divisor,
            exact: format(exactW) + " × " + format(exactH),
            rounded: Math.abs(exactW - w) > 1e-9 || Math.abs(exactH - h) > 1e-9,
            scale: format(percentage)};
}

// Fit inside a bounding rectangle without cropping. Integer cross-products
// choose the limiting axis exactly (each product is at most 10^14).
function fitSize(widthText, heightText, maxWidthText, maxHeightText, allowUpscale) {
    var width = number(widthText), height = number(heightText);
    var maxWidth = number(maxWidthText), maxHeight = number(maxHeightText);
    if (![width, height, maxWidth, maxHeight].every(function(n) { return n !== null && Number.isInteger(n) && n >= 1 && n <= 10000000; }))
        return failure("크기는 1~10,000,000 사이의 정수로 입력하세요.");
    if (typeof allowUpscale !== "boolean") return failure("확대 여부를 선택하세요.");
    var result, limitingAxis;
    if (!allowUpscale && width <= maxWidth && height <= maxHeight) {
        result = resize(width, height, width, "width");
        limitingAxis = "original";
    } else {
        limitingAxis = maxWidth * height <= maxHeight * width ? "width" : "height";
        result = resize(width, height, limitingAxis === "width" ? maxWidth : maxHeight, limitingAxis);
    }
    if (!result.ok) return result;
    result.limitingAxis = limitingAxis;
    return result;
}

// Largest integer rectangle with the exact requested aspect ratio. Reducing
// the ratio first avoids discarding usable pixels for equivalent large ratios.
// Odd leftover pixels go to the right/bottom, keeping the crop centered.
function centerCrop(widthText, heightText, ratioWidthText, ratioHeightText) {
    const width = number(widthText), height = number(heightText);
    const rw = number(ratioWidthText), rh = number(ratioHeightText);
    if (![width, height, rw, rh].every(n => Number.isInteger(n) && n >= 1 && n <= 10000000))
        return failure("크기와 비율은 1~10,000,000 사이의 정수로 입력하세요.");
    const divisor = gcd(rw, rh), a = rw / divisor, b = rh / divisor;
    const multiple = Math.min(Math.floor(width / a), Math.floor(height / b));
    if (multiple < 1) return failure("원본 안에 정확한 비율의 정수 픽셀 영역이 없습니다.");
    const w = a * multiple, h = b * multiple;
    const left = Math.floor((width - w) / 2), top = Math.floor((height - h) / 2);
    const right = width - w - left, bottom = height - h - top;
    return {ok:true, width:w, height:h, ratio:a + ":" + b,
            sourceWidth:width, sourceHeight:height, left:left, top:top, right:right, bottom:bottom,
            text:w + " × " + h,
            boundsText:"왼쪽 " + left + " · 위 " + top + " · 오른쪽 " + right + " · 아래 " + bottom + " px",
            coordinates:"x=" + left + ", y=" + top + ", w=" + w + ", h=" + h};
}

// Count actual output pixels after integer rounding, not the requested axis scale.
// Every permitted dimension is <= 10^7, so each product is an exact safe integer.
function pixelSummary(widthText, heightText, result) {
    const w = number(widthText), h = number(heightText);
    if (!result || result.ok !== true || ![w, h, result.width, result.height]
            .every(n => Number.isInteger(n) && n >= 1 && n <= 10000000)) return null;
    const source = w * h, output = result.width * result.height;
    const percent = output / source * 100;
    // Keep positive tiny values and values just below/above 100 distinguishable.
    const rounded = Number(percent.toFixed(2));
    const relative = output === source ? "100%" : percent < 0.01 ? "<0.01%"
        : rounded === 100 ? (output < source ? "<100%" : ">100%")
        : rounded + "%";
    const grouped = n => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
    return {sourcePixels: source, outputPixels: output, relative: relative,
            text: grouped(output) + " px · 원본 " + relative};
}

function percent(baseText, amountText, mode) {
    var base = number(baseText), amount = number(amountText);
    if (base === null) return failure(numberError(baseText));
    if (amount === null) return failure(numberError(amountText));
    var value;
    if (mode === "part") value = base * amount / 100;
    else if (mode === "change") {
        if (base <= 0) return failure("증감률의 이전 값은 0보다 커야 합니다.");
        value = (amount - base) / base * 100;
    } else if (mode === "discount") {
        if (base < 0 || amount < 0 || amount > 100) return failure("원래 값은 0 이상, 할인율은 0~100%로 입력하세요.");
        value = base * (1 - amount / 100);
    } else return failure("계산 방식을 선택하세요.");
    if (!Number.isFinite(value)) return failure("결과가 계산 가능한 범위를 벗어났습니다.");
    var nonzero = mode === "part" ? base !== 0 && amount !== 0
        : mode === "change" ? amount !== base : base !== 0 && amount !== 100;
    if (nonzero && value === 0) return failure("결과가 표현 가능한 숫자 범위보다 작습니다.");
    return {ok: true, value: value, text: format(value), suffix: mode === "change" ? "%" : ""};
}

function color(text) {
    if (typeof text !== "string") return null;
    var hex = text.trim().replace(/^#/, "");
    if (/^[0-9a-f]{3}$/i.test(hex)) hex = hex.split("").map(function(c) { return c + c; }).join("");
    if (!/^[0-9a-f]{6}$/i.test(hex)) return null;
    var rgb = [0, 2, 4].map(function(at) { return parseInt(hex.slice(at, at + 2), 16); });
    var r = rgb[0] / 255, g = rgb[1] / 255, b = rgb[2] / 255;
    var high = Math.max(r, g, b), low = Math.min(r, g, b), delta = high - low;
    var lightness = (high + low) / 2, hue = 0, saturation = 0;
    if (delta) {
        // Fully saturated 8-bit colors can otherwise yield 1 + machine epsilon.
        saturation = Math.min(1, delta / (1 - Math.abs(2 * lightness - 1)));
        hue = high === r ? ((g - b) / delta) % 6 : high === g ? (b - r) / delta + 2 : (r - g) / delta + 4;
        hue = (hue * 60 + 360) % 360;
    }
    var hsl = [hue, saturation * 100, lightness * 100];
    return {hex: "#" + hex.toUpperCase(), rgb: rgb, hsl: hsl,
            rgbText: "rgb(" + rgb.join(", ") + ")",
            // Keep full channels for editing; three decimal places also preserve
            // the original 8-bit RGB when the copied HSL is converted back.
            hslText: "hsl(" + Number(hsl[0].toFixed(3)) + ", " + Number(hsl[1].toFixed(3)) + "%, " + Number(hsl[2].toFixed(3)) + "%)"};
}

function rgbColor(r, g, b) {
    var values = [r, g, b].map(number);
    if (!values.every(function(n) { return n !== null && Number.isInteger(n) && n >= 0 && n <= 255; })) return null;
    return color(values.map(function(n) { return n.toString(16).padStart(2, "0"); }).join(""));
}

// "120°", "120deg", "50%" are accepted: the fields are labelled H° S% L%.
function unitless(text, suffix) {
    return typeof text === "string" ? text.normalize("NFKC").trim().replace(suffix, "").trim() : text;
}
function hslColor(h, s, l) {
    var hue = number(unitless(h, /(?:°|deg)$/i)), saturation = number(unitless(s, /%$/)), lightness = number(unitless(l, /%$/));
    if (hue === null || saturation === null || lightness === null
            || saturation < 0 || saturation > 100 || lightness < 0 || lightness > 100) return null;
    hue = ((hue % 360) + 360) % 360;
    saturation /= 100;
    lightness /= 100;
    var chroma = (1 - Math.abs(2 * lightness - 1)) * saturation;
    var secondary = chroma * (1 - Math.abs((hue / 60) % 2 - 1));
    var channels = hue < 60 ? [chroma, secondary, 0] : hue < 120 ? [secondary, chroma, 0]
        : hue < 180 ? [0, chroma, secondary] : hue < 240 ? [0, secondary, chroma]
        : hue < 300 ? [secondary, 0, chroma] : [chroma, 0, secondary];
    var offset = lightness - chroma / 2;
    // HEX and integer RGB are the shared, 8-bit representation of a source color.
    return rgbColor.apply(null, channels.map(function(channel) { return Math.round((channel + offset) * 255); }));
}

// Read the opaque color codes that the tool itself copies, plus the
// equivalent space-separated CSS syntax. Alpha remains a separate input;
// reject it here rather than silently dropping transparency.
function colorCode(text) {
    if (typeof text !== "string" || text.length > 96) return null;
    var input = text.normalize("NFKC").trim();
    var hex = color(input);
    if (hex) return hex;
    var match = /^(rgb|hsl)\(\s*([^()]*)\s*\)$/i.exec(input);
    if (!match || match[2].indexOf("/") !== -1) return null;
    var body = match[2].trim();
    var fields = body.indexOf(",") >= 0 ? body.split(",").map(function(value) { return value.trim(); })
        : body.split(/\s+/);
    if (fields.length !== 3) return null;
    if (match[1].toLowerCase() === "rgb") {
        if (!fields.every(function(value) { return /^\d{1,3}$/.test(value); })) return null;
        return rgbColor.apply(null, fields);
    }
    // Require the CSS percent units on S and L. Reuse the existing hue
    // wrapping and 8-bit conversion; no clamping or expression evaluation.
    if (!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:deg)?$/i.test(fields[0])
            || !fields.slice(1).every(function(value) { return /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)%$/.test(value); })) return null;
    return hslColor.apply(null, fields);
}

function rgba(front, opacityText) {
    var source = color(front), percent = number(opacityText);
    if (!source) return failure("글자 색을 올바르게 입력하세요.");
    if (percent === null || percent < 0 || percent > 100)
        return failure("글자 불투명도는 0~100% 사이의 숫자로 입력하세요.");
    var alpha = percent / 100;
    return {ok: true, rgb: source.rgb, alpha: alpha,
            text: "rgba(" + source.rgb.join(", ") + ", " + format(alpha) + ")"};
}

// Reuse the same sRGB transfer function for WCAG and material color codes.
// Input can be fractional for contrast's alpha-composited channels.
function srgbByteToLinear(n) {
    var s = n / 255;
    return s <= 0.04045 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
}
function colorChannels(front) {
    var source = color(front);
    if (!source) return failure("글자 색을 올바르게 입력하세요.");
    var srgb = source.rgb.map(n => n / 255);
    var linear = source.rgb.map(srgbByteToLinear);
    var channelsText = values => values.map(n => n.toFixed(8)).join(", ");
    return {ok:true, srgb:srgb, linear:linear,
            srgbText:channelsText(srgb), linearText:channelsText(linear)};
}
function luminance(rgb) {
    var linear = rgb.map(srgbByteToLinear);
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2];
}

// Share the exact source-over arithmetic and ratio across display and search.
function compositeChannels(rgb, background, alpha) {
    return rgb.map(function(channel, index) { return channel * alpha + background[index] * (1 - alpha); });
}
function luminanceRatio(l1, l2) {
    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
}

function contrast(front, back, opacityText) {
    // Omitting opacity keeps the existing opaque-color calculation contract.
    var a = rgba(front, opacityText === undefined ? 100 : opacityText), b = color(back);
    if (!a.ok) return a;
    if (!b) return failure("배경 색은 #RGB 또는 #RRGGBB 형식으로 입력하세요.");
    // Source-over composition on an opaque sRGB backdrop. Preserve fractional
    // channels for luminance; round only the separately displayed HEX swatch.
    var composite = compositeChannels(a.rgb, b.rgb, a.alpha);
    var l1 = luminance(composite), l2 = luminance(b.rgb);
    var ratio = luminanceRatio(l1, l2);
    var displayed = Number(ratio.toFixed(2));
    var roundedBoundary = [3, 4.5, 7].find(function(threshold) { return ratio < threshold && displayed >= threshold; }) || 0;
    // Classification uses the full value, never the rounded display value.
    return {ok: true, value: ratio, text: ratio.toFixed(2) + ":1", aa: ratio >= 4.5, large: ratio >= 3, aaa: ratio >= 7,
            compositeRgb: composite, compositeHex: rgbColor.apply(null, composite.map(Math.round)).hex,
            roundedBoundary: roundedBoundary};
}

// Suggest a passing 8-bit shade, keeping the background and opacity fixed.
// Along either RGB path to black/white, luminance is monotonic. Starting
// below AA, the passing suffix (if any) can be found with a binary search.
// This is a two-path correction, not a perceptual nearest-color optimizer.
function suggestContrast(front, back, opacityText) {
    var original = color(front), current = contrast(front, back, opacityText);
    if (!current.ok) return current;
    if (current.aa) return {ok: true, changed: false, hex: original.hex, text: current.text, value: current.value};
    // The public contrast call above already validated these inputs.
    // During binary search, do not generate HEX/HSL/display strings for
    // each intermediate shade or reparse the unchanged background.
    var background = color(back).rgb;
    var alpha = number(opacityText === undefined ? 100 : opacityText) / 100;
    var backgroundLuminance = luminance(background);
    var best = null;
    for (var endpoint of [0, 255]) {
        var at = function(step) {
            return original.rgb.map(function(channel) {
                return Math.round(channel + (endpoint - channel) * step / 255);
            });
        };
        var passing = function(rgb) {
            return luminanceRatio(luminance(compositeChannels(rgb, background, alpha)), backgroundLuminance) >= 4.5;
        };
        if (!passing(at(255))) continue;
        var low = 0, high = 255;
        while (high - low > 1) {
            var middle = Math.floor((low + high) / 2);
            if (passing(at(middle))) high = middle;
            else low = middle;
        }
        var shade = rgbColor.apply(null, at(high));
        var distance = shade.rgb.reduce(function(sum, channel, i) {
            return sum + Math.pow(channel - original.rgb[i], 2);
        }, 0);
        var corrected = contrast(shade.hex, back, opacityText);
        if (corrected.aa && (!best || distance < best.distance))
            best = {ok: true, changed: true, hex: shade.hex, text: corrected.text,
                    value: corrected.value, distance: distance};
    }
    return best || failure("현재 불투명도에서는 일반 글자 AA 대비를 충족할 수 없습니다. 불투명도를 높여 보세요.");
}

 // Transfer planning uses the same SI/IEC scales as the converter. Efficiency
 // is the usable fraction of nominal speed, not a measured connection.
// Keep the common path in ordinary arithmetic. When products become
// subnormal, normalize each positive factor before combining its exponent;
// an intermediate zero must not turn a representable ratio into infinity.
function transferRatio(numerator, denominator) {
    const top = numerator.reduce((a,b) => a*b, 1);
    const bottom = denominator.reduce((a,b) => a*b, 1);
    const minNormal = Math.pow(2,-1022);
    if (Number.isFinite(top) && Number.isFinite(bottom) && top >= minNormal && bottom >= minNormal)
        return top / bottom;
    let mantissa = 1, exponent = 0;
    for (const [factors, sign] of [[numerator,1],[denominator,-1]]) {
        for (const value of factors) {
            const power = Math.floor(Math.log2(value));
            const fraction = value / Math.pow(2,power);
            mantissa = sign > 0 ? mantissa * fraction : mantissa / fraction;
            exponent += sign * power;
        }
    }
    const shift = Math.floor(Math.log2(mantissa));
    mantissa /= Math.pow(2,shift);
    exponent += shift;
    if (exponent < -1075) return 0;
    if (exponent === -1075) return (mantissa / 2) * Number.MIN_VALUE;
    return mantissa * Math.pow(2,exponent);
}
// Estimates are conservative to the next whole second, except when binary
// arithmetic leaves only a few ULPs of noise above an exact integer.
function settledTransferSeconds(seconds) {
    const nearest = Math.round(seconds);
    // Cap the absolute tolerance as well: large, representable fractions
    // (for example 1e15 + 0.25 seconds) must still be rounded upward.
    const tolerance = Math.min(1e-7, 4 * Number.EPSILON * nearest);
    return nearest >= 1 && Math.abs(seconds-nearest) <= tolerance ? nearest : seconds;
}

function transferPlan(sizeText, sizeUnit, speedText, speedUnit, efficiencyText, mode, durationText, durationUnit) {
    const scale = (category, unit) => categories.find(c => c.id === category).units.find(u => u.id === unit)?.scale;
    const size = number(sizeText), sizeScale = scale("data",sizeUnit), efficiency = number(efficiencyText);
    if (!(size > 0) || !sizeScale) return failure("전송할 용량과 단위를 확인하세요.");
    if (!(efficiency > 0 && efficiency <= 100)) return failure("유효 전송률은 0% 초과, 100% 이하입니다.");
    const numerator = [size, sizeScale, 100];
    if (mode === "time") {
        const speed = number(speedText), speedScale = scale("data-rate",speedUnit);
        if (!(speed > 0) || !speedScale) return failure("전송 속도와 단위를 확인하세요.");
        const seconds = transferRatio(numerator,[speed,speedScale,efficiency]);
        if (!(seconds > 0) || !Number.isFinite(seconds) || seconds > Number.MAX_SAFE_INTEGER)
            return failure("예상 시간이 계산 범위를 벗어났습니다.");
        const settled = settledTransferSeconds(seconds);
        let rest = Math.ceil(settled);
        const days = Math.floor(rest / 86400); rest %= 86400;
        const hours = Math.floor(rest / 3600); rest %= 3600;
        const minutes = Math.floor(rest / 60); rest %= 60;
        const text = settled < 1 ? "1초 미만" : [days ? days + "일" : "", hours ? hours + "시간" : "",
            minutes ? minutes + "분" : "", rest ? rest + "초" : ""].filter(Boolean).join(" ");
        return {ok:true,seconds:seconds,text:text,copyValue:copy(seconds),detail:"초 단위 약 " + format(seconds) + " · 예상값"};
    }
    if (mode === "rate") {
        const duration = number(durationText), durationScale = scale("duration",durationUnit);
        if (!(duration > 0) || !durationScale) return failure("목표 시간과 단위를 확인하세요.");
        const megabits = transferRatio(numerator,[duration,durationScale,efficiency,125000]);
        if (!(megabits > 0) || !Number.isFinite(megabits) || megabits > Number.MAX_SAFE_INTEGER)
            return failure("필요 속도가 계산 범위를 벗어났습니다.");
        return {ok:true,megabits:megabits,unit:"Mbps",text:format(megabits)+" Mbps",
            copyValue:copy(megabits),detail:"명목 속도 약 " + format(megabits/8) + " MB/s"};
    }
    return failure("계산 방식을 선택하세요.");
}

// One common pixel scale for the source, result and (when present) fit box.
// Never enlarge an extreme thin rectangle to a misleading minimum thickness.
// The caller may show exact numeric labels instead of subpixel geometry.
function ratioPreviewGeometry(viewWidth, viewHeight, sourceWidth, sourceHeight, result, bounds) {
    const dim = n => Number.isSafeInteger(n) && n >= 1 && n <= 10000000;
    if (!Number.isFinite(viewWidth) || !Number.isFinite(viewHeight)
            || viewWidth <= 0 || viewHeight <= 0 || !result || result.ok !== true
            || ![sourceWidth, sourceHeight, result.width, result.height].every(dim)) return null;
    const crop = result.sourceWidth !== undefined || result.sourceHeight !== undefined;
    if (crop && (result.sourceWidth !== sourceWidth || result.sourceHeight !== sourceHeight
            || ![result.left,result.top,result.right,result.bottom].every(n => Number.isSafeInteger(n) && n >= 0)
            || result.left + result.width + result.right !== sourceWidth
            || result.top + result.height + result.bottom !== sourceHeight)) return null;
    if (bounds && (crop || ![bounds.width,bounds.height].every(dim)
            || result.width > bounds.width || result.height > bounds.height)) return null;
    const gap = Math.min(12, viewWidth / 4);
    const slot = crop ? viewWidth : (viewWidth - gap) / 2;
    const scale = Math.min(slot / Math.max(sourceWidth,result.width,bounds ? bounds.width : 0),
        viewHeight / Math.max(sourceHeight,result.height,bounds ? bounds.height : 0));
    if (!Number.isFinite(scale) || scale <= 0) return null;
    const centered = (w,h,cx) => ({x:cx-w*scale/2,y:(viewHeight-h*scale)/2,width:w*scale,height:h*scale});
    const source = centered(sourceWidth,sourceHeight,crop ? viewWidth/2 : slot/2);
    const output = crop ? {x:source.x+result.left*scale,y:source.y+result.top*scale,
        width:result.width*scale,height:result.height*scale}
        : centered(result.width,result.height,slot+gap+slot/2);
    const limit = bounds ? centered(bounds.width,bounds.height,slot+gap+slot/2) : null;
    const legible = [source,output].concat(limit ? [limit] : [])
        .every(rect => rect.width >= 3 && rect.height >= 3);
    return {source:source,output:output,limit:limit,scale:scale,legible:legible};
}
