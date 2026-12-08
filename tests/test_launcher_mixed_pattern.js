// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');
const logic = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../companion-shell/LauncherLogic.js'), 'utf8')
    .replace(/^\.pragma library\s*$/m, ''), logic);
const plain = v => JSON.parse(JSON.stringify(v));

test('mixed Hangul matching preserves all leading consonant ranges', () => {
    for (let cp = 0xac00; cp <= 0xd7a3; cp++) {
        const ch = String.fromCharCode(cp);
        const initial = String.fromCharCode(0x1100 + Math.floor((cp - 0xac00) / 588));
        assert.equal(logic.mixedNameTier(ch + '림', initial + '림'), 0);
        assert.equal(logic.mixedNameTier(ch + '림판', initial + '림'), 1);
        assert.equal(logic.mixedNameTier('A' + ch + '림', initial + '림'), 2);
        const other = String.fromCharCode(0x1100 + (cp - 0xac00 < 588 ? 1 : 0));
        assert.equal(logic.mixedNameTier(ch + '림', other + '림'), -1);
    }
    for (const ch of ['[', ']', '.', '*', '+', '?', '(', ')', '^', '$', '|', '\\', '\ud800']) {
        assert.equal(logic.mixedNameTier('가' + ch + '림', 'ᄀ' + ch + '림'), 0);
        assert.equal(logic.mixedNameTier('가X림', 'ᄀ' + ch + '림'), -1);
    }
});

test('recovery compiles a single pattern and keeps priority and category', () => {
    let calls = 0;
    const original = logic.initials;
    logic.initials = value => { calls++; return original(value); };
    try {
        const records = Array.from({length:1000}, (_,i) => ({compactName:'그림도구가나다라'+i,
            categories:['other'],entry:{id:String(i)}}));
        records.push({compactName:'그림판',categories:['graphics'],entry:{id:'exact'}},
            {compactName:'그림판도구',categories:['graphics'],entry:{id:'prefix'}},
            {compactName:'새그림판',categories:['graphics'],entry:{id:'inside'}});
        assert.deepEqual(plain(logic.recoverNameForms(records, 'ᄀ림ᄑ', '')),
            [{entry:{id:'exact'},tier:15},{entry:{id:'prefix'},tier:16},{entry:{id:'inside'},tier:17}]);
        assert.deepEqual(plain(logic.recoverNameForms(records, 'ᄀ림ᄑ', 'other')), []);
        assert.equal(calls, 0);
    } finally { logic.initials = original; }
});
