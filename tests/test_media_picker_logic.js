// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const P = require("./qml_js_loader")("MediaPickerLogic.js");
test("only exact live instance in the same picker and source may commit", () => {
    const source={}, other={}, a={dbusName:"same"}, b={dbusName:"same"};
    for(const oldEpoch of [0,1,2])
        for(const epoch of [0,1,2])
            for(const oldSource of [source,other])
                for(const oldCandidate of [a,b,null])
                    for(const candidate of [a,b,null])
                        for(const available of [false,true])
                            for(const live of [[],[a],[b],[a,b]]) {
                                const old={epoch:oldEpoch,source:oldSource,candidate:oldCandidate};
                                const current={epoch,source,candidate};
                                assert.equal(P.validChoice(old,current,live,available),
                                    available&&oldEpoch===epoch&&oldSource===source&&!!candidate&&oldCandidate===candidate&&live.includes(candidate));
                            }
    assert.equal(P.validChoice(null,null,[],true),false);
});
test("keyboard navigation stays in actual current row order", () => {
    for(let n=1;n<=100;n++)
        for(let i=0;i<n;i++){
            assert.equal(P.navigationIndex(i,n,"up"),Math.max(0,i-1));
            assert.equal(P.navigationIndex(i,n,"down"),Math.min(n-1,i+1));
            assert.equal(P.navigationIndex(i,n,"home"),0);
            assert.equal(P.navigationIndex(i,n,"end"),n-1);
        }
    assert.equal(P.navigationIndex(-1,0,"down"),-1);
    assert.equal(P.navigationIndex(-1,3,"down"),0);
    assert.equal(P.navigationIndex(-1,3,"up"),2);
});
