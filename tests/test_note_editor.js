const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const load = require('./qml_js_loader.js');
const { characterCount, matchStarts, stepMatch, stepFromSelection, resetText, formatEdit, replacementEdit, replacementPlan } = load(path.join(__dirname, '../apps/native/qml/NoteEditor.js'));
const starts = (text, query) => Array.from(matchStarts(text, query));

test('counts Unicode code points like Python rather than UTF-16 units', () => {
    for (const [text, count] of [['', 0], ['한글\n😀', 4], ['e\u0301', 2], ['👩‍💻', 3], ['😀'.repeat(65536), 65536]]) {
        assert.equal(characterCount(text), count);
    }
});

test('matches literal text at UTF-16 positions, with no case folding or overlapping matches', () => {
    assert.deepEqual(starts('😀한글\n😀한글', '한글'), [2, 7]);
    assert.deepEqual(starts('aAaA', 'A'), [1, 3]);
    assert.deepEqual(starts('aaaa', 'aa'), [0, 2]);
    assert.deepEqual(starts('a.b aXb a.b', 'a.b'), [0, 8]);
    assert.deepEqual(starts('a\nb', '\n'), [1]);
    assert.deepEqual(starts('a b', ' '), [1]);
    assert.deepEqual(starts('café', 'cafe\u0301'), []);
    assert.deepEqual(starts('abc', ''), []);
    assert.deepEqual(starts('abc', 'd'), []);
});

test('navigation wraps both ways and handles absent or stale selections', () => {
    assert.equal(stepMatch(0, -1, 1), -1);
    assert.equal(stepMatch(3, -1, 1), 0);
    assert.equal(stepMatch(3, -1, -1), 2);
    assert.equal(stepMatch(3, 2, 1), 0);
    assert.equal(stepMatch(3, 0, -1), 2);
    assert.equal(stepMatch(3, 1, 1), 2);
    assert.equal(stepMatch(3, 1, -1), 0);
    assert.equal(stepMatch(3, 7, 1), 0);
});

test('navigation resumes from a UTF-16 caret or selection and wraps only at boundaries', () => {
    const positions = starts('😀한글\n😀한글\nx\n한글\n한글', '한글');
    assert.deepEqual(positions, [2, 7, 12, 15]);
    assert.equal(stepFromSelection(positions, 2, 10, 10, 1), 2);
    assert.equal(stepFromSelection(positions, 2, 10, 10, -1), 1);
    assert.equal(stepFromSelection(positions, 2, 13, 13, 1), 2);
    assert.equal(stepFromSelection(positions, 2, 13, 13, -1), 2);
    assert.equal(stepFromSelection(positions, 2, 12, 14, 1), 3);
    assert.equal(stepFromSelection(positions, 2, 12, 14, -1), 1);
    assert.equal(stepFromSelection(positions, 2, 17, 17, 1), 0);
    assert.equal(stepFromSelection(positions, 2, 0, 0, -1), 3);
    assert.equal(stepFromSelection([], 2, 0, 0, 1), -1);
});

test('binary navigation agrees with linear reference for every selection in a bounded fixture', () => {
    for (const source of ['aaaaaa','😀한글😀한글 x 한글','a b a a b a','']) {
        for (const query of ['a','aa','😀','한글','x']) {
            const positions = starts(source,query);
            for(let start=0;start<=source.length;start++) for(let end=start;end<=source.length;end++) {
                const caret = start===end;
                const forward=positions.findIndex(at=>caret ? at+query.length>end : at>=end);
                const previous=positions.reduce((last,at,i)=>(caret ? at<start : at+query.length<=start) ? i:last,-1);
                assert.equal(stepFromSelection(positions,query.length,start,end,1),positions.length ? (forward<0?0:forward) : -1);
                assert.equal(stepFromSelection(positions,query.length,start,end,-1),positions.length ? (previous<0?positions.length-1:previous) : -1);
            }
        }
    }
});

test('reset forces a replacement when native undo history exists for identical text', () => {
    for (const value of ['', 'same']) {
        let text = value;
        const writes = [];
        const control = {
            canUndo: false, canRedo: true,
            get text() { return text; },
            set text(next) {
                writes.push(next);
                if (text !== next) this.canUndo = this.canRedo = false;
                text = next;
            }
        };
        resetText(control, value);
        assert.equal(control.text, value);
        assert.equal(control.canRedo, false);
        assert.equal(writes.length, 2);
        assert.notEqual(writes[0], value);
    }
});

function formatted(source, start, end, command) {
    const edit = formatEdit(source, start, end, command);
    if (!edit) return null;
    return [source.slice(0, edit.start) + edit.text + source.slice(edit.end), edit.selectionStart, edit.selectionEnd];
}

test('inline formatting preserves UTF-16 selection and surrounding whitespace', () => {
    assert.deepEqual(formatted('A 😀한글 Z', 1, 7, 'bold'), ['A **😀한글** Z', 4, 8]);
    assert.deepEqual(formatted('abc', 1, 1, 'italic'), ['a**bc', 2, 2]);
    assert.deepEqual(formatted('a`b', 0, 3, 'code'), ['``a`b``', 2, 5]);
    assert.deepEqual(formatted('`a`', 0, 3, 'code'), ['`` `a` ``', 3, 6]);
    assert.equal(formatted('a\nb', 0, 3, 'bold'), null);
    assert.equal(formatted('😀', 1, 1, 'bold'), null);
});

test('line formatting affects only selected lines and retains indentation and cursor', () => {
    assert.deepEqual(formatted('one\n  two\nthree', 7, 7, 'heading'), ['one\n  ## two\nthree', 10, 10]);
    assert.deepEqual(formatted('one\n\ntwo\nlast', 0, 9, 'bullet'), ['- one\n\n- two\nlast', 0, 12]);
    assert.deepEqual(formatted('', 0, 0, 'quote'), ['> ', 2, 2]);
    assert.equal(formatted('## title', 4, 4, 'heading'), null);
    assert.equal(formatted('- item', 3, 3, 'bullet'), null);
});

test('checklist creation preserves completed tasks and converts bullets', () => {
    const source = '- one\n  * two\n- [x] done\n\nplain';
    const result = '- [ ] one\n  * [ ] two\n- [x] done\n\n- [ ] plain';
    assert.deepEqual(formatted(source, 0, source.length, 'checklist'), [result, 0, result.length]);
    assert.deepEqual(formatted('', 0, 0, 'checklist'), ['- [ ] ', 6, 6]);
    assert.equal(formatted('- [X] done', 4, 4, 'checklist'), null);
});

test('checklist completion toggles existing tasks only, including mixed selections', () => {
    const source = '- [ ] one\nplain\n  + [X] two';
    const checked = '- [x] one\nplain\n  + [x] two';
    const unchecked = '- [ ] one\nplain\n  + [ ] two';
    assert.deepEqual(formatted(source, 0, source.length, 'toggleTask'), [checked, 0, checked.length]);
    assert.deepEqual(formatted(checked, 0, checked.length, 'toggleTask'), [unchecked, 0, unchecked.length]);
    assert.equal(formatted('plain', 0, 0, 'toggleTask'), null);
});

test('invalid ranges, commands and oversized results do not modify the body', () => {
    assert.equal(formatted('abc', -1, 0, 'bold'), null);
    assert.equal(formatted('abc', 2, 1, 'bold'), null);
    assert.equal(formatted('abc', 0, 4, 'bold'), null);
    assert.equal(formatted('abc', 0, 0, 'unknown'), null);
    assert.equal(formatted('😀'.repeat(65535), 0, 0, 'bold'), null);
});


test('literal replace uses exact UTF-16 match and preserves unrelated text', () => {
    const source = '😀한글\n😀한글';
    assert.deepEqual(JSON.parse(JSON.stringify(replacementEdit(source,'한글','프로젝트',7,false))),
        {start:7,end:9,text:'프로젝트',count:1,caret:11});
    assert.deepEqual(JSON.parse(JSON.stringify(replacementEdit(source,'한글','',2,false))),
        {start:2,end:4,text:'',count:1,caret:2});
    for (const offset of [-1,1,3,4,9]) assert.equal(replacementEdit(source,'한글','x',offset,false),null);
    assert.equal(replacementEdit(source,'','x',0,false),null);
    assert.equal(replacementEdit(source,'한글','한글',2,false),null);
    assert.equal(replacementEdit('aAaA','A','x',0,false),null);
});

test('replace all uses original nonoverlapping literal matches without recursive expansion', () => {
    assert.deepEqual(JSON.parse(JSON.stringify(replacementEdit('x a.a aXa a.a y','a.a','$&',-1,true))),
        {start:2,end:13,text:'$& aXa $&',count:2,caret:11});
    assert.deepEqual(JSON.parse(JSON.stringify(replacementEdit('aaaa','aa','aaa',-1,true))),
        {start:0,end:4,text:'aaaaaa',count:2,caret:6});
    assert.equal(replacementEdit('x','missing','a',-1,true),null);
    assert.equal(replacementEdit('a'.repeat(65536),'a','aa',-1,true),null);
    assert.equal(replacementEdit('😀'.repeat(65536),'😀','😀😀',-1,true),null);
    assert.equal(replacementEdit('a'.repeat(65537),'a','',0,false).count,1);
    assert.equal(replacementEdit('a','a','\0',0,false),null);
    assert.equal(replacementEdit('a','a','\ud800',0,false),null);
    assert.equal(replacementEdit('😀','\ud83d','x',0,false),null);
});

test('replacement preview validates budget and returns only the range and count', () => {
    assert.deepEqual({...replacementPlan('😀한글 한글', '한글', '$&', -1, true)},
        {start:2,end:7,count:2});
    assert.deepEqual({...replacementPlan('aaaaa', 'aa', 'x', 2, false)},
        {start:2,end:4,count:1});
    assert.equal(replacementPlan('aaaaa', 'aa', 'x', 1, false), null);
    assert.equal(replacementPlan('a'.repeat(65536), 'a', 'aa', -1, true), null);
    assert.equal(replacementPlan('😀'.repeat(65536), '😀', '', -1, true).count, 65536);
    assert.equal(replacementPlan('a', 'a', '\0', -1, true), null);
    assert.equal(replacementPlan('a', 'a', 'a', -1, true), null);
});

test('character counting preserves code-point semantics including unpaired surrogates', () => {
    for (const text of ['', '한국어\nabc'.repeat(100), '👩‍💻😀'.repeat(100),
                        '\ud800a\udc00\ud800\ud800\udc00\udc00', '\udfff\ud800',
                        '\ud800\udc00\udbff\udfff']) {
        assert.equal(characterCount(text), Array.from(text).length);
    }
});

test('replacement preview and edit agree for every offset and literal query', () => {
    for (const source of ['aaaaa', '😀한글😀한글', 'a.a a.a', 'aAaA', '']) {
        for (const query of ['aa', '한글', '😀', 'a', 'a.a', '']) {
            for (const replacement of ['', 'x', '$&', '😀', query]) {
                for (const all of [false, true]) {
                    for (let offset = -1; offset <= source.length; offset++) {
                        const plan = replacementPlan(source, query, replacement, offset, all);
                        const edit = replacementEdit(source, query, replacement, offset, all);
                        assert.deepEqual(plan && {...plan}, edit && {start:edit.start,end:edit.end,count:edit.count});
                    }
                }
            }
        }
    }
});


test('formatting keeps the exact code-point limit across UTF-16 fast and slow paths', () => {
    for (const unit of ['a', '한', '😀']) {
        const fits = unit.repeat(65532);
        const tooLong = unit.repeat(65533);
        assert.ok(formatEdit(fits, 0, 0, 'bold'));
        assert.equal(formatEdit(tooLong, 0, 0, 'bold'), null);
    }
    const mixed = 'a'.repeat(65530) + '😀😀';
    assert.ok(formatEdit(mixed, 0, 0, 'bold'));
    assert.equal(formatEdit(mixed + '한', 0, 0, 'bold'), null);
});

test('task toggle handles large mixed selections and ignores non-task lines', () => {
    const checked = '- [x] done\n'.repeat(1000);
    const source = checked + 'plain\n- [ ] last';
    const edit = formatEdit(source, 0, source.length, 'toggleTask');
    assert.equal(edit.text, checked + 'plain\n- [x] last');
    const next = formatEdit(edit.text, 0, edit.text.length, 'toggleTask');
    assert.equal(next.text, '- [ ] done\n'.repeat(1000) + 'plain\n- [ ] last');
});


test('task toggle leaves fenced examples untouched and bases completion on real tasks only', () => {
    const source = '- [x] actual\n\x60\x60\x60md\n- [ ] example\n\x60\x60\x60\n- [x] other';
    const expected = '- [ ] actual\n\x60\x60\x60md\n- [ ] example\n\x60\x60\x60\n- [ ] other';
    assert.deepEqual(formatted(source,0,source.length,'toggleTask'),[expected,0,expected.length]);
    const mixed = '- [ ] actual\n~~~\n- [X] example\n~~~\n  + [X] nested';
    const changed = '- [x] actual\n~~~\n- [X] example\n~~~\n  + [x] nested';
    assert.deepEqual(formatted(mixed,0,mixed.length,'toggleTask'),[changed,0,changed.length]);
});
test('task toggle recognizes an opening fence before the selection and strict close boundaries', () => {
    for(const source of ['\x60\x60\x60\x60md\n\x60\x60\x60\n- [ ] example\n\x60\x60\x60\x60',
        '~~~\n~~~ bad\n- [ ] example\n~~~',
        '~~~\n~~~\u00a0\n- [ ] example\n~~~',
        '~~~\r\n- [ ] example\r\n~~~\r\n',
        '~~~\n- [ ] example']){
        const at=source.indexOf('example');
        assert.equal(formatted(source,at,at,'toggleTask'),null);
        assert.equal(formatted(source,at-6,at+7,'toggleTask'),null);
    }
    const source='~~~\n- [ ] example\n~~~\t\n- [ ] actual';
    const at=source.indexOf('actual');
    assert.deepEqual(formatted(source,at,at,'toggleTask'),[source.replace('- [ ] actual','- [x] actual'),at,at]);
});


test('case-insensitive literal search preserves original UTF-16 positions',()=>{
    for(const [source,query,expected] of [
        ['😀a.A A.a aXa','a.a',[2,6]],['K K k','k',[0,2,4]],['Σ σ ς','σ',[0,2,4]],
        ['𐐀 𐐨','𐐨',[0,3]],['İ i ı I','i',[2,6]],['Straße STRASSE','straße',[0]],
        ['e\u0301 é','é',[3]],['aAaa','aa',[0,2]]])
        assert.deepEqual(Array.from(matchStarts(source,query,true)),expected);
    for(const char of ['[',']','(',')','{','}','\\','^','$','*','+','?','|','.','/'])
        assert.deepEqual(Array.from(matchStarts('x'+char+'y'+char,char,true)),[1,3]);
});
test('case-insensitive replacement excludes unchanged occurrences',()=>{
    const source='😀foo FOO FoO bar foo';
    assert.deepEqual({...replacementPlan(source,'foo','foo',-1,true,true)},{start:6,end:13,count:2});
    assert.deepEqual({...replacementEdit(source,'foo','foo',-1,true,true)},
        {start:6,end:13,text:'foo foo',count:2,caret:13});
    assert.equal(replacementEdit(source,'foo','foo',2,false,true),null);
    assert.deepEqual({...replacementEdit(source,'foo','foo',6,false,true)},
        {start:6,end:9,text:'foo',count:1,caret:9});
    assert.equal(replacementPlan('foo foo','foo','foo',-1,true,true),null);
    assert.equal(replacementPlan('FOO','foo','foo',-1,true),null);
    assert.equal(replacementEdit('A'.repeat(65536),'a','aa',-1,true,true),null);
    assert.equal(replacementEdit('𐐀'.repeat(65536),'𐐨','',-1,true,true).count,65536);
});
test('case-insensitive preview and edit agree across offsets and case combinations',()=>{
    for(const source of ['aAaAa','😀foo FOO Foo','Σ σ ς','K K k','𐐀 𐐨','a.a A.A',''])
        for(const query of ['a','aa','foo','FOO','σ','k','𐐨','a.a',''])
            for(const replacement of ['',query,'foo','$&','😀'])
                for(const all of [true,false])
                    for(let offset=-1;offset<=source.length;offset++){
                        const plan=replacementPlan(source,query,replacement,offset,all,true);
                        const edit=replacementEdit(source,query,replacement,offset,all,true);
                        assert.deepEqual(plan&&{...plan},edit&&{start:edit.start,end:edit.end,count:edit.count});
                        if(edit) {
                            const matches=Array.from(matchStarts(source,query,true))
                                .filter(at=>(all||at===offset)&&source.slice(at,at+query.length)!==replacement);
                            assert.equal(edit.count,matches.length);
                            let expected=source;
                            for(const at of matches.reverse())expected=expected.slice(0,at)+replacement+expected.slice(at+query.length);
                            assert.equal(source.slice(0,edit.start)+edit.text+source.slice(edit.end),expected);
                        }
                    }
});
