const test = require('node:test');
const assert = require('node:assert/strict');
const {visibleRows} = require('./qml_js_loader.js')('RecentFileView.js');

const rows = [
    {id:'a', name:'캐릭터2.blend', folder:'/작업/모델링'},
    {id:'b', name:'캐릭터10.blend', folder:'/작업/렌더링'},
    {id:'c', name:'텍스처.png', folder:'/작업/캐릭터'},
    {id:'d', name:'캐릭 터.blend', folder:'/다른'},
    {id:'e', name:'ㅋㄹㅌ.txt', folder:'/다른'},
    {id:'f', name:'캐릭터.blend', folder:'/작업/모델링'},
];
const ids = values => Array.from(values, row => row.id);
const find = (query, folder='', sort='recent', extension='') => ids(visibleRows(rows, query, folder, sort, extension));

test('Hangul initials match names and folders without crossing separators', () => {
    assert.deepEqual(find('ㅋㄹㅌ'), ['a','b','c','e','f']);
    assert.deepEqual(find('ᄏᄅᄐ'), ['a','b','c','e','f']);
    assert.deepEqual(find('ㅁㄷㄹ'), ['a','f']);
    assert.deepEqual(find('ㅋ'), ['a','b','c','d','e','f']);
    assert.deepEqual(find('ㅋㄹㅌ', '/다른'), ['e']);
});

test('mixed terms compose with extension, folder, natural order and exact phrase', () => {
    assert.deepEqual(find('ㅋㄹㅌ ＢＬＥＮＤ', '', 'name', '.blend'), ['a','b','f']);
    assert.deepEqual(find('ㅋㄹㅌ ㅁㄷㄹ', '/작업/모델링'), ['a','f']);
    assert.deepEqual(find('"ㅋㄹㅌ"'), ['e']);
    assert.deepEqual(find('"캐릭 터"'), ['d']);
    assert.deepEqual(find('캐ㄹㅌ'), []);
    assert.deepEqual(find(''), ids(rows));
    assert.equal(visibleRows(rows,'ㅋㄹㅌ','','recent')[0], rows[0]);
    assert.deepEqual(ids(rows), ['a','b','c','d','e','f']);
});

test('all modern Hangul syllables map to the correct initial', () => {
    const initials = 'ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ';
    const syllables = Array.from({length:11172}, (_, i) => ({id:i,name:String.fromCharCode(0xac00+i),folder:'/tmp'}));
    for (let i=0; i<initials.length; i++) {
        const expected = Array.from({length:588}, (_, j) => i*588+j);
        assert.deepEqual(ids(visibleRows(syllables, initials[i], '', 'recent')), expected);
    }
});
