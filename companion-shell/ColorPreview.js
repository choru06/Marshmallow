// SPDX-License-Identifier: MIT
.pragma library
.import "ToolMath.js" as MathTools

// Mathematical source-over uses fractional RGB. The preview and copied
// composite HEX are 8-bit. Near a threshold their classifications can differ.
function comparison(result, background) {
    if (!result || !result.ok || !background) return null;
    const painted = MathTools.contrast(result.compositeHex, background, 100);
    if (!painted.ok) return null;
    return {text:painted.text, value:painted.value, aa:painted.aa, large:painted.large, aaa:painted.aaa,
        differs:painted.aa !== result.aa || painted.large !== result.large || painted.aaa !== result.aaa};
}
function levels(result) {
    if (!result || typeof result.aa !== "boolean") return "";
    return "일반 글자 AA " + (result.aa ? "충족" : "미달")
        + " · 큰 글자 AA " + (result.large ? "충족" : "미달")
        + " · AAA " + (result.aaa ? "충족" : "미달");
}
