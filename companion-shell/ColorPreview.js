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

// Only inputs relevant to the requested color operation own its intent.
// Source codes do not depend on background/opacity; composite and the
// contrast recommendation do, even if rounding yields the same HEX.
function actionIntent(kind,mode,foreground,background,rgba,result,suggestion,ready) {
    if (ready !== true || !foreground || typeof foreground.hex !== "string") return "";
    const source=[kind,mode,foreground.hex];
    if (["HEX","RGB","HSL"].includes(kind)) return JSON.stringify(source);
    if (!rgba || !rgba.ok || !Number.isFinite(rgba.alpha)) return "";
    source.push(rgba.alpha);
    if (kind==="RGBA") return JSON.stringify(source);
    if (!background || !result || !result.ok) return "";
    source.push(background.hex,result.compositeHex);
    if (kind==="composite") return JSON.stringify(source);
    if (kind==="suggestion" && suggestion && suggestion.ok && suggestion.changed)
        return JSON.stringify(source.concat([suggestion.hex,suggestion.text]));
    return "";
}
