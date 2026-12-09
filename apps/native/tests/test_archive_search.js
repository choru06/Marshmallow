const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const qml = fs.readFileSync(path.join(__dirname,'../qml/ArchiveManager.qml'),'utf8');
function load(qml) {
    const start=qml.indexOf('    function sortRows'), end=qml.indexOf('    function bytes');
    return new Function(qml.slice(start,end)+';return {sortRows,filterRows,searchIndex:typeof searchIndex==="function"?searchIndex:()=>({})}')();
}
const api=load(qml);
function row(name,directory=false,size=0,packed=0){return {name,directory,size,packed};}
test('archive search matches all words in any order, NFC and exact phrases',()=>{
    const rows=[row('Cafe\u0301/한글 Frame 12.png'),row('Cafe\u0301/Frame Other 12.png'),row('folder/Frame 12',true),row('other/texture.png')];
    const index=api.searchIndex(rows);
    assert.deepEqual(api.filterRows(rows,'12 CAFÉ 한글',false,index),[rows[0]]);
    assert.deepEqual(api.filterRows(rows,'  frame 12 frame ',true,index),rows.slice(0,2));
    assert.deepEqual(api.filterRows(rows,'"frame 12"',false,index),[rows[0],rows[2]]);
    assert.deepEqual(api.filterRows(rows,'"frame 12"',true,index),[rows[0]]);
    assert.equal(api.filterRows(rows,'  ',false,index),rows);
    assert.deepEqual(api.filterRows(rows,'',true,index),[rows[0],rows[1],rows[3]]);
});
test('search normalization is lazy and performed once per sorted snapshot',()=>{
    let reads=0;
    const rows=Array.from({length:5000},(_,i)=>({get name(){reads++;return 'Assets/Frame '+i+'.png'},directory:false}));
    const index=api.searchIndex(rows);
    assert.equal(api.filterRows(rows,'',false,index),rows);
    assert.equal(reads,0);
    api.filterRows(rows,'frame',false,index);
    assert.equal(reads,5000);
    for(const q of ['frame 1','png 12','frame 123','no match','frame',''])
        api.filterRows(rows,q,true,index);
    assert.equal(reads,5000);
    const replacement=[row('Other/Texture.exr')];
    assert.deepEqual(api.filterRows(replacement,'texture',false,index),replacement);
    assert.deepEqual(api.filterRows(replacement,'frame',false,index),[]);
});
test('indexed search agrees with independent reference across all orders and filters',()=>{
    const rows=Array.from({length:5000},(_,i)=>row(['Cafe\u0301/Frame ','한글/texture ','Assets/','Other/Frame '][i%4]+i,i%4===2,i%63,i%17));
    for(const mode of ['name','size','packed']){
        const ordered=api.sortRows(rows,mode),index=api.searchIndex(ordered), snapshot=ordered.slice();
        for(const [query,terms] of [['',[]],['12 frame',['12','frame']],['CAFÉ',['café']],['"frame 12"',['frame 12']],['한글 13',['한글','13']],['missing',['missing']]])
            for(const filesOnly of [false,true]){
                const expected=ordered.filter(r=>(!filesOnly||!r.directory)&&terms.every(term=>r.name.normalize('NFC').toLocaleLowerCase().includes(term)));
                assert.deepEqual(api.filterRows(ordered,query,filesOnly,index),expected);
            }
        assert.deepEqual(ordered,snapshot);
    }
});
