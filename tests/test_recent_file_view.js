const test = require('node:test');
const assert = require('node:assert/strict');
const load = require('./qml_js_loader.js');
const { visibleRows, folderChoices, copyValue, extensionOf, extensionChoices, retainedExpandedId, toggleExpandedId, validProperties, formatSize, retainPropertiesId, metadataSort, validMetadataRows, previewKind, validPreview } = load('RecentFileView.js');
const rows = [
    {id: '1', name: 'Zulu.blend', folder: '/home/user/Work', canOpen: true},
    {id: '2', name: 'alpha.txt', folder: '/home/user/work', canOpen: false},
    {id: '3', name: 'Cafe\u0301.blend', folder: '/home/user/Work', canOpen: true},
    {id: '4', name: 'Alpha.txt', folder: '/home/user/Archive', canOpen: true},
];
const ids = values => Array.from(values, row => row.id);

test('recent preserves provider order; name and folder sort without mutating source', () => {
    assert.deepEqual(ids(visibleRows(rows, '', '', 'recent')), ['1', '2', '3', '4']);
    assert.deepEqual(ids(visibleRows(rows, '', '', 'name')), ['2', '4', '3', '1']);
    assert.deepEqual(ids(visibleRows(rows, '', '', 'folder')), ['4', '3', '1', '2']);
    assert.deepEqual(ids(rows), ['1', '2', '3', '4']);
});

test('exact folder path filtering combines with normalized multi-term search and sort', () => {
    assert.deepEqual(ids(visibleRows(rows, 'ＢＬＥＮＤ work', '/home/user/Work', 'name')), ['3', '1']);
    assert.deepEqual(ids(visibleRows(rows, 'CAFÉ', '/home/user/Work', 'recent')), ['3']);
    assert.deepEqual(ids(visibleRows(rows, '', '/home/user/work', 'recent')), ['2']);
    assert.deepEqual(ids(visibleRows(rows, '', '/home/user/Wor', 'recent')), []);
    assert.deepEqual(ids(visibleRows(rows, 'missing', '', 'recent')), []);
    assert.deepEqual(ids(visibleRows(rows, '  \t ', '', 'recent')), ids(rows));
});

test('folder choices deduplicate exact paths and retain selected missing folder on refresh', () => {
    assert.deepEqual(ids(folderChoices(rows, '')), ['', '/home/user/Archive', '/home/user/Work', '/home/user/work']);
    assert.deepEqual(ids(folderChoices([], '/home/user/Work')), ['', '/home/user/Work']);
    assert.deepEqual(ids(folderChoices(rows, '/gone')), ['', '/gone', '/home/user/Archive', '/home/user/Work', '/home/user/work']);
    assert.deepEqual(ids(folderChoices([], '')), ['']);
});

test('filtering never changes IDs, file permissions or original names', () => {
    const selected = visibleRows(rows, 'alpha', '/home/user/work', 'name');
    assert.equal(selected[0], rows[1]);
    assert.equal(selected[0].canOpen, false);
    assert.equal(visibleRows(rows, 'café', '', 'name')[0].name, 'Cafe\u0301.blend');
});

test('copies original filename or absolute path without URL encoding or normalization', () => {
    const row = {name: '한글 # 100% Cafe\u0301.blend', folder: '/home/user/작업', canOpen: true};
    assert.equal(copyValue(row, 'name'), row.name);
    assert.equal(copyValue(row, 'path'), row.folder + '/' + row.name);
    assert.equal(copyValue({name: 'script.sh', folder: '/', canOpen: false}, 'path'), '/script.sh');
    assert.equal(copyValue({name: 'script.sh', folder: '/', canOpen: false}, 'name'), 'script.sh');
});

test('rejects malformed paths, unsafe display characters and unknown copy kinds', () => {
    for (const name of ['', '.', '..', 'a/b', 'a\0b', 'a\nb', 'a\u202eb']) {
        assert.equal(copyValue({name, folder: '/tmp'}, 'path'), null);
    }
    for (const folder of ['', 'relative', '//tmp', '/tmp/', '/tmp/../x', '/tmp/./x', '/tmp//x', '/tmp/\u200f']) {
        assert.equal(copyValue({name: 'a.txt', folder}, 'path'), null);
    }
    assert.equal(copyValue(null, 'path'), null);
    assert.equal(copyValue({name: 'a.txt', folder: '/tmp'}, 'url'), null);
    assert.equal(copyValue({name: 42, folder: '/tmp'}, 'name'), null);
});


test('extension uses the last literal dot and ignores case without changing filenames', () => {
    for (const [name, expected] of [
        ['Model.BLEND', '.blend'], ['archive.tar.GZ', '.gz'], ['.bashrc', 'none'],
        ['.config.JSON', '.json'], ['README', 'none'], ['name.', 'none'],
        ['..hidden', 'none'], ['file．png', 'none'], ['texture.한글', '.한글'],
        ['file.NONE', '.none'], ['model.blend1', '.blend1'],
    ]) assert.equal(extensionOf(name), expected, name);
});

test('extension choices deduplicate and preserve a missing selection on refresh', () => {
    const samples = [{name:'a.PNG'}, {name:'b.png'}, {name:'.env'}, {name:'x.txt'}];
    assert.deepEqual(ids(extensionChoices(samples, '')), ['', '.png', '.txt', 'none']);
    assert.deepEqual(ids(extensionChoices([], '.blend')), ['', '.blend']);
    assert.deepEqual(ids(extensionChoices([], 'none')), ['', 'none']);
    assert.deepEqual(ids(extensionChoices([], '')), ['']);
});

test('extension filters compose with folder search and sort, preserving row identity', () => {
    const more = rows.concat([{id:'5', name:'.env', folder:'/home/user/Work', canOpen:false},
        {id:'6', name:'other.BLEND1', folder:'/home/user/Work', canOpen:true}]);
    assert.deepEqual(ids(visibleRows(more, 'work', '/home/user/Work', 'name', '.blend')), ['3','1']);
    assert.deepEqual(ids(visibleRows(more, '', '/home/user/Work', 'recent', 'none')), ['5']);
    assert.deepEqual(ids(visibleRows(more, '', '', 'recent', '.blend1')), ['6']);
    assert.deepEqual(ids(visibleRows(more, '', '', 'recent', '.missing')), []);
    assert.equal(visibleRows(more, '', '', 'recent', 'none')[0], more[4]);
    assert.equal(visibleRows(more, '', '', 'recent', 'none')[0].canOpen, false);
    assert.deepEqual(ids(more), ['1','2','3','4','5','6']);
});


test('compact expansion is keyed by identity, not result position', () => {
    assert.equal(toggleExpandedId(rows, '', '2'), '2');
    assert.equal(toggleExpandedId(rows, '2', '2'), '');
    assert.equal(toggleExpandedId(rows, '2', '3'), '3');
    assert.equal(toggleExpandedId(rows, '2', 'missing'), '2');
    const sorted = visibleRows(rows, '', '', 'name');
    assert.equal(retainedExpandedId(sorted, '2'), '2');
});

test('an expanded row that leaves the visible results cannot reappear expanded', () => {
    const filtered = visibleRows(rows, '', '/home/user/Work', 'recent', '.blend');
    const cleared = retainedExpandedId(filtered, '2');
    assert.equal(cleared, '');
    assert.equal(retainedExpandedId(rows, cleared), '');
    assert.equal(retainedExpandedId([], '1'), '');
    assert.equal(toggleExpandedId([], '', '1'), '');
    assert.equal(toggleExpandedId(filtered, '2', 'missing'), '');
});


test('file properties require exact record ID, canonical byte string and valid timestamp', () => {
    const id = 'a'.repeat(64);
    const value = {id, sizeBytes: '9223372036854775807', modifiedMs: 1700000000123};
    assert.equal(validProperties(value, id), true);
    assert.equal(validProperties({...value, sizeBytes: '0', modifiedMs: -1000}, id), true);
    for (const sizeBytes of [1, '', '-1', '01', '1e3', '9223372036854775808', '1\n']) {
        assert.equal(validProperties({...value, sizeBytes}, id), false);
    }
    for (const modifiedMs of ['1', NaN, Infinity, 1.5, 8640000000000001]) {
        assert.equal(validProperties({...value, modifiedMs}, id), false);
    }
    assert.equal(validProperties(value, 'b'.repeat(64)), false);
    assert.equal(validProperties(null, id), false);
    assert.equal(validProperties({...value, id: ''}, ''), false);
    assert.equal(formatSize('9223372036854775807'), '9,223,372,036,854,775,807 B');
    assert.equal(formatSize('0'), '0 B');
});

test('properties are retained only while the requested record and its details remain visible', () => {
    assert.equal(retainPropertiesId(rows, '2', false, ''), '2');
    assert.equal(retainPropertiesId(rows, '2', true, '2'), '2');
    assert.equal(retainPropertiesId(rows, '2', true, '1'), '');
    assert.equal(retainPropertiesId(rows, '2', true, ''), '');
    assert.equal(retainPropertiesId(rows.filter(row => row.id !== '2'), '2', false, ''), '');
    assert.equal(retainPropertiesId([], '2', false, ''), '');
});


test('metadata sorting compares exact decimal sizes and signed modification times, with stable ties', () => {
    const data = [
        {...rows[0], id: 'a'.repeat(64), sizeBytes:'9007199254740992', modifiedMs: 100},
        {...rows[1], id: 'b'.repeat(64), sizeBytes:'9007199254740993', modifiedMs: -1},
        {...rows[2], id: 'c'.repeat(64), sizeBytes:'0', modifiedMs: 100},
        {...rows[3], id: 'd'.repeat(64), sizeBytes:'9007199254740992', modifiedMs: 0},
    ];
    const order = mode => Array.from(visibleRows(data, '', '', mode), row => row.id[0]);
    assert.deepEqual(order('size-desc'), ['b','a','d','c']);
    assert.deepEqual(order('size-asc'), ['c','a','d','b']);
    assert.deepEqual(order('modified-desc'), ['a','c','d','b']);
    assert.deepEqual(order('modified-asc'), ['b','d','a','c']);
    assert.deepEqual(order('recent'), ['a','b','c','d']);
    const filtered = visibleRows(data, 'blend', '/home/user/Work', 'size-asc', '.blend');
    assert.deepEqual(Array.from(filtered, row => row.id[0]), ['c','a']);
    assert.equal(filtered[0], data[2]);
    assert.deepEqual(data.map(row => row.id[0]), ['a','b','c','d']);
});

test('metadata mode and response validation reject missing or malformed sort data', () => {
    const good = {id:'a'.repeat(64), sizeBytes:'1', modifiedMs:0};
    for (const mode of ['size-desc','size-asc','modified-desc','modified-asc']) assert.equal(metadataSort(mode), true);
    for (const mode of ['recent','name','folder','unknown','']) assert.equal(metadataSort(mode), false);
    assert.equal(validMetadataRows([]), true);
    assert.equal(validMetadataRows([good]), true);
    assert.equal(validMetadataRows([good, {id:'b'.repeat(64)}]), false);
    assert.equal(validMetadataRows([{...good, sizeBytes:'01'}]), false);
    assert.equal(validMetadataRows(null), false);
});

test('preview accepts only supported non-executable rows and bounded matching payloads', () => {
    const row = {id: 'a'.repeat(64), name: '한글.MD', canOpen: true};
    assert.equal(previewKind(row), 'text');
    assert.equal(previewKind({...row, name:'Texture.PNG'}), 'image');
    assert.equal(previewKind({...row, name:'계약서.PDF'}), 'pdf');
    for (const name of ['script.sh', 'model.blend', '.txt', 'image.svg'])
        assert.equal(previewKind({...row, name}), '');
    assert.equal(previewKind({...row, canOpen:false}), '');
    const value = {id:row.id, kind:'text', text:'<b>한글</b>\nplain', truncated:false};
    assert.equal(validPreview(value, row), true);
    for (const invalid of [{...value, id:'b'.repeat(64)}, {...value, text:'x'.repeat(4097)},
        {...value, text:'x\n'.repeat(24)}, {...value, text:'\u0000'}, {...value, truncated:'false'}])
        assert.equal(validPreview(invalid, row), false);
    const image = {...row, name:'texture.png'};
    const png = {id:row.id, kind:'image', width:800, height:400, png:'iVBORw0KGgo='};
    assert.equal(validPreview(png, image), true);
    assert.equal(validPreview(png, row), false);
    for (const invalid of [{...png, width:0}, {...png, width:4000, height:4000},
        {...png, png:'https://example.invalid'}, {...png, png:'iVBORw0KGgo\n'},
        {...png, png:'iVBORw0KGgo' + 'A'.repeat(699053)}])
        assert.equal(validPreview(invalid, image), false);
});


test('PDF preview is explicitly typed, bounded to a first-page thumbnail and bound to the selected row', () => {
    const row = {id:'a'.repeat(64), name:'계약서.PDF', canOpen:true};
    const value = {id:row.id, kind:'pdf', width:240, height:320, png:'iVBORw0KGgo='};
    assert.equal(previewKind(row), 'pdf');
    assert.equal(previewKind({...row, canOpen:false}), '');
    assert.equal(validPreview(value,row), true);
    for (const invalid of [{...value, kind:'image'}, {...value, width:321}, {...value, height:321},
        {...value, id:'b'.repeat(64)}, {...value, png:'https://example.invalid'}])
        assert.equal(validPreview(invalid,row), false);
    assert.equal(validPreview(value,{...row,name:'texture.png'}), false);
});


test('shared preview content validation is independent of recent identity', () => {
    const {validPreviewContent: validate} = load('RecentFileView.js');
    assert.equal(validate({kind:'text',text:'plain',truncated:false},'text'),true);
    assert.equal(validate({kind:'pdf',width:320,height:160,png:'iVBORw0KGgo='},'pdf'),true);
    assert.equal(validate({kind:'pdf',width:321,height:160,png:'iVBORw0KGgo='},'pdf'),false);
    assert.equal(validate({kind:'text',text:'plain',truncated:false},'pdf'),false);
    assert.equal(validate({kind:'unknown'},'unknown'),false);
});

test('name and folder sorting use numeric segments without losing recency ties or exact paths', () => {
    const data = [
        {id:'a',name:'shot1_take10.blend',folder:'/작업/폴더10'},
        {id:'b',name:'shot01_take2.blend',folder:'/작업/폴더2'},
        {id:'c',name:'shot1_take2.blend',folder:'/작업/폴더2'},
        {id:'d',name:'SHOT1_TAKE2.BLEND',folder:'/작업/폴더2'},
        {id:'e',name:'shot2_take1.blend',folder:'/작업/폴더1'},
        {id:'f',name:'shot9007199254740993.blend',folder:'/작업/폴더10'},
        {id:'g',name:'shot9007199254740992.blend',folder:'/작업/폴더10'},
    ];
    assert.deepEqual(ids(visibleRows(data,'','','name')), ['c','d','b','a','e','g','f']);
    assert.deepEqual(ids(visibleRows(data,'','','folder')), ['e','c','d','b','a','g','f']);
    assert.deepEqual(ids(folderChoices(data,'')), ['', '/작업/폴더1', '/작업/폴더2', '/작업/폴더10']);
    assert.deepEqual(ids(visibleRows(data,'','/작업/폴더2','name')), ['c','d','b']);
    assert.equal(visibleRows(data,'','','name')[0],data[2]);
    assert.deepEqual(ids(visibleRows(data,'','','recent')),ids(data));
    assert.deepEqual(ids(data),['a','b','c','d','e','f','g']);
});

test('normalized equal names retain recency and case-sensitive folders retain identity', () => {
    const source = [
        {id:'a',name:'Ｃａｆｅ́.txt',folder:'/Work'},
        {id:'b',name:'CAFÉ.txt',folder:'/Work'},
        {id:'c',name:'café.txt',folder:'/work'},
        {id:'d',name:'Alpha.txt',folder:'/Work'}
    ];
    assert.deepEqual(ids(visibleRows(source,'','','name')), ['d','a','b','c']);
    assert.deepEqual(ids(visibleRows(source,'','','folder')), ['d','a','b','c']);
    assert.deepEqual(ids(visibleRows(source,'café','/Work','name','.txt')), ['a','b']);
    assert.equal(visibleRows(source,'','','name')[1],source[0]);
});

test('numeric sort keys preserve arbitrary digit lengths and all zero padding ties', () => {
    const data = [
        {id:'long',name:'take90071992547409930000.txt',folder:'/shots'},
        {id:'short',name:'take90071992547409929999.txt',folder:'/shots'},
        {id:'padded',name:'take0002_02.txt',folder:'/shots'},
        {id:'plain',name:'take2_2.txt',folder:'/shots'},
        {id:'later',name:'take2_10.txt',folder:'/shots'},
        {id:'duplicate',name:'TAKE2_2.txt',folder:'/shots'}
    ];
    const expected = ['plain','duplicate','padded','later','short','long'];
    assert.deepEqual(ids(visibleRows(data,'','','name')), expected);
    assert.deepEqual(ids(visibleRows(data,'','','folder')), expected);
});
