const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const {spawnSync} = require('node:child_process');
const loader = path.resolve(__dirname, '../../../tests/qml_js_loader.js');
const modulePath = path.resolve(__dirname, '../qml/NoteEditor.js');
const {formatEdit} = require(loader)(modulePath);

function toggled(source, start, end = start) {
    const edit = formatEdit(source, start, end, 'toggleTask');
    return edit ? source.slice(0, edit.start) + edit.text + source.slice(edit.end) : source;
}

test('task toggling preserves strict fences and original line endings', () => {
    for (const marker of ['```', '~~~']) {
        for (const separator of ['\u2028', '\u2029', '\r']) {
            const outside = marker + separator + 'x\n- [ ] 작업';
            assert.equal(toggled(outside, outside.length), outside.replace('- [ ]', '- [x]'));
            const inside = marker + '\r\n' + marker + separator + 'x\n- [ ] 예시\n' + marker + '\r\n- [ ] 작업';
            assert.equal(toggled(inside, inside.indexOf('예시')), inside);
            assert.equal(toggled(inside, inside.length), inside.replace('- [ ] 작업', '- [x] 작업'));
            assert.equal(toggled(inside, 0, inside.length), inside.replace('- [ ] 작업', '- [x] 작업'));
        }
    }
});

test('malformed long fence prefixes cannot stall a checklist edit', () => {
    const result = spawnSync(process.execPath, ['-e', `
        const assert = require('node:assert/strict');
        const {formatEdit} = require(process.argv[1])(process.argv[2]);
        for (const marker of ['~', String.fromCharCode(96)]) {
            const source = marker.repeat(60000) + '\\u2028x\\n- [ ] 작업';
            for (let i = 0; i < 3; i++) {
                const caret = source.length;
                const edit = formatEdit(source, caret, caret, 'toggleTask');
                assert.equal(edit.start, source.indexOf('- [ ]'));
                assert.equal(edit.end, caret);
                assert.equal(edit.text, '- [x] 작업');
                assert.equal(edit.selectionStart, caret);
                assert.equal(edit.selectionEnd, caret);
                const full = formatEdit(source, 0, caret, 'toggleTask');
                assert.equal(full.text, source.replace('- [ ]', '- [x]'));
            }
        }
    `, loader, modulePath], {encoding:'utf8', timeout:5000});
    assert.equal(result.error, undefined, String(result.error));
    assert.equal(result.status, 0, result.stderr);
});
