// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');
const policy = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../companion-shell/NotificationPolicy.js'), 'utf8')
    .replace(/^\.pragma library\s*/, ''), policy);

test('plain notification text avoids markup and entity replacement', () => {
    const text = '한글 Blender 3D > 20\r\n'.repeat(1000);
    policy.sample = text;
    vm.runInContext(`var replacements = 0; var originalReplace = String.prototype.replace;
        String.prototype.replace = function(...args) { replacements++; return originalReplace.apply(this,args); };`, policy);
    try {
        assert.equal(policy.cleanText(text), text);
        assert.equal(policy.replacements, 0);
        assert.equal(policy.cleanText('A &amp; B > C'), 'A & B > C');
        assert.equal(policy.replacements, 1);
        assert.equal(policy.cleanText('<b>한글</b><br/>끝'), '한글\n끝');
        assert.equal(policy.replacements, 3);
    } finally { vm.runInContext('String.prototype.replace = originalReplace;', policy); }
});

test('mixed markup, incomplete tags and entity decoding remain unchanged', () => {
    for (const [input, expected] of [
        [null, ''], [0, ''], [42, '42'], ['A > B', 'A > B'],
        ['<b>A</b><BR />B &amp;lt;', 'A\nB &lt;'],
        ['&lt;b&gt; &nbsp; &#x1f600;', '<b> \u00a0 😀'],
        ['A <unfinished &amp;', 'A <unfinished &'],
        ['<b>&#0; &#xD800; &#x110000;</b>', '&#0; &#xD800; &#x110000;'],
        ['A <b &amp;>B', 'A B'], ['&unknown; &AMP;', '&unknown; &AMP;']
    ]) assert.equal(policy.cleanText(input), expected, String(input));
    assert.equal(policy.copyText({summary:'A > B', body:'<b>한글</b> &amp;'}), 'A > B\n한글 &');
});
