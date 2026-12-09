// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const {test}=require("node:test");
const logic=require("./qml_js_loader")("DesktopNavigatorLogic.js");
const spec=()=>({query:"",kind:"all",page:0});
const sample=()=>({ok:true,epoch:"0123456789abcdef",active:1,query:"",kind:"all",page:0,total:3,entries:[
    {kind:"app",key:"org.blender.Blender",title:"Blender",detail:"Model",workspace:3,count:2,hidden:1,target:"1111111111111111"},
    {kind:"group",key:"2222222222222222",title:"스냅 그룹 2",detail:"Blender / Krita",workspace:3,count:2,hidden:1,target:"1111111111111111"},
    {kind:"workspace",key:"4",title:"작업 공간 4",detail:"",workspace:4,count:0,hidden:0,target:""}
]});
test("catalog schema and request bounds",()=>{
    assert.equal(logic.command(spec()).join("|"),"marshmallow-compositor|--group-control|catalog||all|0");
    assert.equal(logic.validReply(sample(),spec()),true);
    assert.equal(logic.command({...spec(),kind:"profiles"}),null);
    assert.equal(logic.command({...spec(),query:"a".repeat(129)}),null);
    assert.equal(logic.command({...spec(),page:65536}),null);
    for (const mutate of [
        r=>r.query="stale",r=>r.kind="groups",r=>r.total=4,r=>r.entries[0].target="bad",
        r=>r.entries[1].count=1,r=>r.entries[1].hidden=2,r=>r.entries[2].key="5",
        r=>r.entries[2].target="1111111111111111",r=>r.entries[0].hidden=3,
        r=>r.entries[2]=r.entries[0],r=>r.entries[0].workspace=10
    ]) {const r=sample();mutate(r);assert.equal(logic.validReply(r,spec()),false);}
});
test("actions only navigate validated rows with actual workspace and epoch",()=>{
    const r=sample(),s=spec();
    assert.equal(logic.action(r,s,r.entries[0]).join("|"),"marshmallow-compositor|--group-control|navigate|window|1|3|1111111111111111|0123456789abcdef");
    assert.equal(logic.action(r,s,r.entries[1]).join("|"),"marshmallow-compositor|--group-control|navigate|group|1|3|1111111111111111|0123456789abcdef");
    assert.equal(logic.action(r,s,r.entries[2]).join("|"),"marshmallow-compositor|--group-control|navigate|workspace|1|4||0123456789abcdef");
    assert.equal(logic.action(r,s,{...r.entries[0]}),null);
    r.entries[1].hidden=2;r.entries[1].target="";
    assert.equal(logic.action(r,s,r.entries[1]),null);
    r.active=4;
    assert.equal(logic.action(r,s,r.entries[2]),null);
});
test("local profile and fixed tool search never returns executable data",()=>{
    const profiles=[{name:"creative",status:"saved",workspace:3,members:[{appId:"org.blender.Blender"},{appId:"Krita"}]},
        {name:"empty",status:"missing",workspace:0,members:[]}];
    assert.equal(logic.localRows({...spec(),kind:"profiles",query:"blender krita"},profiles)[0].key,"creative");
    assert.equal(logic.localRows({...spec(),kind:"profiles",query:"empty"},profiles).length,0);
    assert.equal(logic.localRows({...spec(),kind:"tools",query:"ㅊ ㄱㅅ"},profiles)[0].key,"window-search");
    assert.equal(logic.localRows({...spec(),kind:"tools",query:"hex"},profiles)[0].key,"color");
    assert.equal(logic.localRows({...spec(),kind:"tools",query:"sh -c"},profiles).length,0);
    assert.equal(logic.localRows({...spec(),kind:"apps"},profiles).length,0);
    assert.equal(logic.localRows({...spec(),kind:"tools",query:"window-search"},profiles)[0].key,"window-search");
});
test("keyboard selection clamps and preserves category identity",()=>{
    const rows=sample().entries;
    assert.equal(logic.nextIndex(rows,2,1),2);
    assert.equal(logic.nextIndex(rows,0,-1),0);
    assert.equal(logic.nextIndex([],0,1),-1);
    assert.equal(logic.restoreIndex(rows,rows[1]),1);
    assert.equal(logic.restoreIndex(rows,{kind:"workspace",key:"missing"}),0);
    assert.equal(logic.safeLabel("a\u202eb"),"a\ufffdb");
});

test("query plan preserves original relevance across mixed script and delimiter inputs",()=>{
    const Search=require("./qml_js_loader")("WindowSearchLogic.js");
    function initials(s) {
    const letters="ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ";
    return Array.from(s,c=>{const n=c.charCodeAt(0);return n>=0xac00&&n<=0xd7a3?letters[Math.floor((n-0xac00)/588)]:c;}).join("");
}

    function reference(query,fields) {
    const tokens=Search.queryTokens(query.toLowerCase());
    const values=fields.map(v=>String(v).toLowerCase());
    let score=0;
    for (const t of tokens) {
        let best=0;
        for (const v of values) {
            const compact=v.replace(/[\s._-]/g,""),needle=t.replace(/[\s._-]/g,"");
            best=Math.max(best,v===t?100:v.startsWith(t)?85:v.includes(t)?65:
                needle&&compact.includes(needle)?50:/^[ㄱ-ㅎ]+$/.test(t)&&initials(v).includes(t)?45:0);
        }
        if (!best) return -1;
        score+=best;
    }
    return score;
}

    const words=["","blender","Blender","org.kde.krita","a-b","a_b","a/b","a.b","a\ufeffb",
        "a\u2003b","한글","작업환경","ㅈㅇㅎㄱ","ㄱ","ㄳ","Éditeur","😀","x/y","_","-","/","İ","Σ","a b","B","a"];
    let seed=0x12345678;
    function random(n) { seed=(Math.imul(seed,1664525)+1013904223)>>>0; return (seed>>>8)%n; }
    for(let i=0;i<2000;i++) {
        const fields=Array.from({length:random(35)},()=>words[random(words.length)]);
        const query=Array.from({length:random(9)},()=>words[random(words.length)]).join([" ","\u3000","\u00a0"][random(3)]);
        assert.equal(logic.localScore(query,fields),reference(query,fields),JSON.stringify({query,fields}));
    }
    // Exact matches must still beat earlier prefixes, compact and initial matches.
    assert.equal(logic.localScore("blender",["blender project","b-l-e-n-d-e-r","Blender"]),100);
    assert.equal(logic.localScore("blender krita",["Blender","Krita"]),200);
    assert.equal(logic.localScore("","".split("")),0);
});
