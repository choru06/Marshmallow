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
    vm.runInContext('var replacements = 0; var originalReplace = String.prototype.replace; String.prototype.replace = function(...args) { replacements++; return originalReplace.apply(this, args); };', policy);
    try {
        for (const text of ['한글 Blender 작업 완료 😀', 'a > b', 'a < b', '', 'x'.repeat(65536)])
            assert.equal(policy.cleanText(text), text);
        assert.equal(policy.copyText({summary:'완료',body:'저장했습니다'}), '완료\n저장했습니다');
        assert.equal(policy.replacements, 0);
        assert.equal(policy.cleanText('a<br/>b &amp; c'), 'a\nb & c');
        assert.ok(policy.replacements > 0);
    } finally { vm.runInContext('String.prototype.replace = originalReplace;', policy); }
});

test('markup order, numeric references and malformed text are unchanged', () => {
    for (const [source, expected] of [
        ['<b>A</b><BR />B &amp; &nbsp;', 'A\nB & \u00a0'],
        ['<a href="x&unknown;">x</a> &lt;img&gt;', 'x <img>'],
        ['&amp;lt; &unknown; &#0; &#xD800; &#x80; &#x1F600;', '&lt; &unknown; &#0; &#xD800; &#x80; 😀'],
        ['a > b <unfinished &amp;', 'a > b <unfinished &'],
        ['< <br> tail <', '< \n tail <'],
        ['x &#39; &quot; &apos; &#0000032;', 'x \' " \'  '],
        [null, ''], [false, ''], [17, '17']
    ]) assert.equal(policy.cleanText(source), expected, JSON.stringify(source));
});
