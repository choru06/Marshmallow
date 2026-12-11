// Reproduce with Node: node apps/native/tests/benchmark_music_search.js
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const qml = fs.readFileSync(path.join(__dirname, '../qml/Music.qml'), 'utf8');
const source = qml.slice(qml.indexOf('    function filterTracks'), qml.indexOf('    function clearFilters'));
const filterTracks = new Function(source + ';return filterTracks')();
// The historical single-term reference remains a valid performance baseline.
// New phrase/initial/AND semantics are exercised in test_music_search_contract.js.
const reference = (tracks, artist, album, query) => tracks.filter(t => (!artist || t.artist === artist)
    && (!album || t.album === album) && (t.title + ' ' + t.artist + ' ' + t.album)
        .normalize('NFC').toLowerCase().includes(query.normalize('NFC').toLowerCase()));
const tracks = Array.from({length:1000}, (_, i) => ({id:String(i),
    title:['가나다 Café','Marshmallow','Track','한글'][i%4]+i,
    artist:['Artist A','아티스트 B',''][i%3], album:['Album','앨범',''][i%3]}));
const index = {tracks, keys:[]};
for (const a of ['','Artist A','아티스트 B','missing'])
    for (const b of ['','Album','앨범','missing'])
        for (const q of ['','a','CAFÉ','cafe\u0301','한글','한글','missing','Track',''])
            assert.deepEqual(filterTracks(index,a,b,q),reference(tracks,a,b,q));
const lazy = {tracks,keys:[]};
assert.equal(filterTracks(lazy,'','','').length,1000);
assert.equal(lazy.keys.length,0);
filterTracks(lazy,'Artist A','','a');
assert.equal(lazy.keys.filter(k=>k!==undefined).length,334);
const queries = ['a','ar','art','arti','artist','한','한글','cafe\u0301','mar','mallow','missing'];
const runs = [[],[]];
for (let i=0;i<21;i++) for (const j of (i%2?[1,0]:[0,1])) {
    const t=Date.now();
    for(let rep=0;rep<10;rep++) for(const q of queries)
        j ? filterTracks(index,'','',q) : reference(tracks,'','',q);
    runs[j].push((Date.now()-t)/110);
}
console.log('median ms/query',runs.map(a=>a.sort((a,b)=>a-b)[10]));
