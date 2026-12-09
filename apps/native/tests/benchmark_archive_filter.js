// Run with node apps/native/tests/benchmark_archive_filter.js
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const qml = fs.readFileSync(path.join(__dirname,'../qml/ArchiveManager.qml'),'utf8');
const source = qml.slice(qml.indexOf('    function sortRows'),qml.indexOf('    function bytes'));
const {sortRows,filterRows} = new Function(source+';return {sortRows,filterRows,searchIndex}')();
const reference = (catalog,filesOnly,query,sortMode) => (catalog.rows || []).filter(r => (!filesOnly || !r.directory) && (!query || r.name.toLocaleLowerCase().includes(query.toLocaleLowerCase()))).sort((a,b) => sortMode === "size" ? b.size-a.size : sortMode === "packed" ? b.packed-a.packed : a.name.localeCompare(b.name));
const rows = Array.from({length:5000},(_,i)=>({
    name:['작업/Scene','Textures/Café','notes/Å','Assets/','misc/data'][i%5]+String((i*1637)%5000),
    directory:i%5===3,size:(i*7919)%400,packed:(i*1171)%100}));
for(const mode of ['name','size','packed']) {
    const sorted=sortRows(rows,mode),index=searchIndex(sorted);
    for(const q of ['','a','작업','scene','CAFÉ','Textures/','no match','data12'])
        for(const f of [true,false])
            assert.deepEqual(filterRows(sorted,q,f,index),reference({rows},f,q,mode));
}
const sorted=sortRows(rows,'name'),index=searchIndex(sorted);
const qs=['a','as','ass','asse','asset','assets','Textures','작업','café','no match'];
const times=[[],[]];
for(let i=0;i<21;i++) for(const j of i%2?[1,0]:[0,1]) {
    const start=Date.now();
    for(let k=0;k<3;k++) for(const q of qs)
        j?filterRows(sorted,q,false,index):reference({rows},false,q,'name');
    times[j].push((Date.now()-start)/30);
}
console.log('median ms/query',times.map(a=>a.sort((x,y)=>x-y)[10]));
