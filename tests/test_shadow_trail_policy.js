// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const L = require("./qml_js_loader")("ShadowLighting.js");
test("moving trail honors effective quality, presentation and all accessibility switches", () => {
    for (const quality of ["simple","balanced","detail"])
    for (const presentation of [false,true])
    for (const strength of [0,0.5,1,NaN,Infinity])
    for (const highContrast of [false,true])
    for (const reduceTransparency of [false,true])
    for (const reducedMotion of [false,true])
    for (const animationsEnabled of [false,true])
    for (const motionEnabled of [false,true]) {
        const theme={highContrast,reduceTransparency,reducedMotion,animationsEnabled,motionEnabled};
        const expected=quality!=="simple" && presentation && Number.isFinite(strength) && strength>0
            && !highContrast && !reduceTransparency && !reducedMotion && animationsEnabled && motionEnabled;
        assert.equal(L.trailAllowed(theme,quality,presentation,strength),expected);
    }
    assert.equal(L.trailAllowed(null,"balanced",true,1),true);
    assert.equal(L.trailAllowed({},"balanced",true,1),true);
});
