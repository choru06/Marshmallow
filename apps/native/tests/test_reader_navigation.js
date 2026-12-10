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

const refreshSource=qml.slice(qml.indexOf('    function refresh('),qml.indexOf('    function resetPage()'));
for(const edge of [undefined,0,-1,1]) for(const pageError of [true,false])
 for(const rowIds of [[],['a'],['a','b']]) for(const initial of ['','a','stale'])
  for(const focused of [false,true]) {
    const page={ok:!pageError,rows:rowIds.map(id=>({id})),offset:100,total:200,pageSize:100};
    const actual=new Function('page','initial','focused','edge',`let feed="",feeds=[],pageOffset=0,mode="",search={text:""},bodySearch=false,oldest=false,pageError=false,pageScope="",failedPage=null,rows=[],pageTotal=0,pageSize=100,selectedId=initial,focusReading=focused;const host={readerPage:()=>page};function select(id){selectedId=id} ${refreshSource};refresh(edge);return [selectedId,focusReading]`)(page,initial,focused,edge);
    const chosen=(!pageError&&rowIds.length&&(edge===1||edge===-1))?rowIds[edge===1?0:rowIds.length-1]:!pageError&&rowIds.includes(initial)?initial:'';
    assert.deepEqual(actual,[chosen,focused&&!!chosen]);
  }
