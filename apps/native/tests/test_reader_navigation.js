// node apps/native/tests/test_reader_navigation.js
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const qml=fs.readFileSync(path.join(__dirname,'../qml/Reader.qml'),'utf8');
const src=qml.slice(qml.indexOf('    function articleNavigation'),qml.indexOf('    function requestRefresh'));
const navigation=new Function(src+';return articleNavigation')();
for(const total of [0,1,2,99,100,101,200,201,600])
 for(let offset=0;offset<=Math.max(0,total-1);offset+=100) {
    const rows=Array.from({length:Math.min(100,total-offset)},(_,i)=>({id:String(offset+i)}));
    for(const id of ['', 'missing',...rows.map(x=>x.id)]) for(const blocked of [true,false]) {
        const pos=rows.some(x=>x.id===id)?Number(id)+1:0;
        const ready=!blocked&&rows.length>0;
        assert.deepEqual(navigation(rows,id,offset,total,blocked),{position:pos,previous:ready&&(!pos||pos>1),next:ready&&(!pos||pos<total)});
    }
 }
