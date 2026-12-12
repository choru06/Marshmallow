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
test('narrowing visits only implied candidates and file-only never removes directories from its cache',()=>{
    const rows=Array.from({length:5000},(_,i)=>row((i%100===0?'Scene ':'Other ')+i,i%200===0));
    const index=api.searchIndex(rows);
    assert.equal(api.filterRows(rows,'scene',true,index).length,25);
    let reads=0;
    index.keys=index.keys.map(key=>({includes(term){reads++;return key.includes(term)}}));
    const expected=rows.filter(r=>r.name.toLowerCase().includes('scene 1'));
    assert.deepEqual(api.filterRows(rows,'"scene 1"',false,index),expected);
    assert.equal(reads,50);
    reads=0;
    assert.deepEqual(api.filterRows(rows,'"scene 1"',true,index),expected.filter(r=>!r.directory));
    assert.deepEqual(api.filterRows(rows,'"scene 1"',false,index),expected);
    assert.equal(reads,0);
    // Relaxing or splitting a phrase does not imply the previous phrase.
    reads=0;
    assert.deepEqual(api.filterRows(rows,'scene 1',false,index),rows.filter(r=>r.name.toLowerCase().includes('scene')&&r.name.includes('1')));
    assert.ok(reads>=rows.length);
    reads=0;
    api.filterRows(rows,'1 scene scene',true,index);
    assert.equal(reads,0);
});
test('empty matches can refine without scanning, clearing drops terms, new snapshots never inherit candidates',()=>{
    const rows=[row('한글 Café/scene 1'),row('scene 2',true),row('Other')];
    const index=api.searchIndex(rows);
    assert.deepEqual(api.filterRows(rows,'missing',false,index),[]);
    let reads=0;
    index.keys=index.keys.map(key=>({includes(term){reads++;return key.includes(term)}}));
    assert.deepEqual(api.filterRows(rows,'missing-more',false,index),[]);
    assert.equal(reads,0);
    assert.equal(api.filterRows(rows,'',false,index),rows);
    assert.deepEqual(index.terms,[]);
    assert.equal(index.matches,null);
    assert.equal(index.result,null);
    assert.equal(index.files,null);
    assert.deepEqual(api.filterRows(rows,'한글 CAFÉ',false,index),[rows[0]]);
    const replacement=[row('missing-more')];
    assert.deepEqual(api.filterRows(replacement,'missing-more',false,index),replacement);
});

function initialReference(value){
    const compat='ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ';
    let out='';
    for(const ch of value){
        const code=ch.charCodeAt(0);
        if(code>=0xac00&&code<=0xd7a3)out+=compat[Math.floor((code-0xac00)/588)];
        else if(code>=0x1100&&code<=0x1112)out+=compat[code-0x1100];
        else out+=ch;
    }
    return out;
}
function referenceMatch(value,term,quoted){
    if(value.includes(term))return true;
    const consonants='ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎᄀᄁᄂᄃᄄᄅᄆᄇᄈᄉᄊᄋᄌᄍᄎᄏᄐᄑᄒ';
    return !quoted&&term.length>0&&Array.from(term).every(ch=>consonants.includes(ch))
        &&initialReference(value).includes(initialReference(term));
}

test('query transitions preserve exact reference order through typing, deletion, phrase changes and toggles',()=>{
    const rows=Array.from({length:5000},(_,i)=>row(['Cafe\u0301/Frame ','한글/texture ','Assets/','Other/Frame '][i%4]+i,i%4===2,i%63,i%17));
    const queries=['f','fr','frame','frame 1','1 frame','frame 12','"frame 12"','frame 12','frame','',
        'ᄒ','한','한글','한글 1','1 한글','ㅎ','ㅎㄱ','"ㅎㄱ"','ㅎㄱ','ㅎㄱ 1','1 ㅎㄱ','cafe\u0301','café fr','"café/frame 1"','missing','missing-more','other',''];
    for(const mode of ['name','size','packed']){
        const ordered=api.sortRows(rows,mode), index=api.searchIndex(ordered);
        for(const query of queries)for(const only of [true,false,true]){
            const needle=query.normalize('NFC').toLocaleLowerCase().trim();
            const quoted=needle.length>2&&needle.startsWith('"')&&needle.endsWith('"');
            const terms=quoted?[needle.slice(1,-1)]:needle.split(/\s+/).filter(Boolean);
            const expected=ordered.filter(r=>(!only||!r.directory)&&terms.every(t=>referenceMatch(r.name.normalize('NFC').toLocaleLowerCase(),t,quoted)));
            assert.deepEqual(api.filterRows(ordered,query,only,index),expected);
        }
    }
});

test('Hangul initial words are optional alternatives to literal matching',()=>{
    const rows=[row('작업/캐릭터 모델 12.blend'),row('작업/카메라 12.blend'),
        row('ᄏᄅᄐ/mesh.png'),row('ㄱㅅ/참고.png',true),
        row('각/산.png'),row('카 라 타.png'),row('가수.jpg'),row('ㄳ.png')];
    const index=api.searchIndex(rows);
    for(const [query,ids] of [
        ['ㅋㄹㅌ 12 blend',[0]],['ᄏᄅᄐ',[0,2]],['ㅋㄹㅌ',[0,2]],
        ['"ㅋㄹㅌ"',[]],['"ᄏᄅᄐ"',[2]],['ㅋㄹㅌ',[0,2]],
        ['ㄱㅅ',[3,6]],['"ㄱㅅ"',[3]],['ㄱㅅ',[3,6]],['ㄱ/ㅅ',[]],['ㄳ',[7]],
        ['작업 ㅋㄹㅌ',[0]],['ㅋㄹㅌ 작업',[0]],['캐릭터 ㅋㄹㅌ',[0]],
        ['ㅋㄹㅌmesh',[]],['ㅋㄹㅌ mesh',[2]],['ㅋ ㄹ ㅌ',[0,2,5]]
    ]) {
        const expected=ids.map(i=>rows[i]);
        assert.deepEqual(api.filterRows(rows,query,false,index),expected,query);
        assert.deepEqual(api.filterRows(rows,query,true,index),expected.filter(r=>!r.directory),query);
        assert.deepEqual(api.filterRows(rows,query,false,index),expected,query);
    }
});
test('literal typing and browsing do not build a Hangul projection; refinement reuses it',()=>{
    const rows=Array.from({length:5000},(_,i)=>row((i%100===0?'캐릭터 ':'다른 ')+i,i%200===0));
    const index=api.searchIndex(rows);
    api.filterRows(rows,'',false,index);
    assert.equal(index.initialKeys,null);
    api.filterRows(rows,'캐릭터',false,index);
    assert.equal(index.initialKeys,null);
    assert.equal(api.filterRows(rows,'ㅋ',true,index).length,25);
    const projection=index.initialKeys;
    assert.equal(projection.filter(x=>x!==undefined).length,5000);
    let reads=0;
    index.keys=index.keys.map(key=>({includes(term){reads++;return key.includes(term)}}));
    const expected=rows.filter(r=>r.name.startsWith('캐릭터'));
    assert.deepEqual(api.filterRows(rows,'ㅋㄹㅌ',false,index),expected);
    assert.equal(reads,50);
    assert.equal(index.initialKeys,projection);
    reads=0;
    assert.deepEqual(api.filterRows(rows,'ㅋㄹㅌ',true,index),expected.filter(r=>!r.directory));
    assert.equal(reads,0);
    api.filterRows(rows,'',false,index);
    assert.deepEqual(index.terms,[]);
    assert.deepEqual(index.initialTerms,[]);
    assert.equal(index.matches,null);
    assert.equal(index.initialKeys,projection);
});
