// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const {test}=require("node:test");
const logic=require("./qml_js_loader")("DesktopPaletteLogic.js");
const sample=()=>[{name:"creative",status:"saved",workspace:3,members:[{appId:"org.blender.Blender"},{appId:"org.kde.krita"}]},
    {name:"",status:"missing",workspace:0,members:[]}];
const live=()=>({query:"blender",windows:[{id:"1111111111111111",title:"Blender",app:"blender",workspace:3,hidden:false,group:"",groupSize:0}]});
test("rank exact, prefix, Korean initials, AND and delimiters",()=>{
    assert.equal(logic.rank("색상",["색상"])>logic.rank("색상",["색상 도구"]),true);
    assert.equal(logic.rank("ㅈㅇㅎㄱ",["작업환경"])>0,true);
    assert.equal(logic.rank("orgkde",["org.kde.krita"])>0,true);
    assert.equal(logic.rank("blender krita",["org.blender.Blender","org.kde.krita"])>0,true);
    assert.equal(logic.rank("blender missing",["org.blender.Blender"]),-1);
    assert.equal(logic.validQuery("x".repeat(129)),false);
    assert.equal(logic.validQuery("a\nb"),false);
    assert.equal(logic.validQuery("a b c d e f g h i"),false);
    assert.equal(logic.validQuery(""),true);
});
test("local routes keep shell available without live sources",()=>{
    assert.equal(logic.localRows("색상","all",[])[0].tab,"color");
    assert.equal(logic.localRows("세계 시간","tool",[])[0].tab,"world");
    assert.equal(logic.localRows("workspace 3","workspace",[])[0].workspace,3);
    assert.equal(logic.localRows("blender krita","profile",sample())[0].name,"creative");
    assert.equal(logic.localRows("기본 슬롯","profile",sample())[0].name,"");
    assert.equal(logic.localRows("","workspace",[]).length,9);
    assert.equal(logic.localRows("","tool",[]).length,12);
    assert.equal(logic.localRows("","window",sample()).length,0);
    assert.equal(logic.localRows("","bad",sample()).length,0);
});
test("combined results and key identity withstand late profile arrival",()=>{
    const rows=logic.combinedRows("blender","all",sample(),live());
    assert.equal(rows[0].kind,"window");
    assert.equal(rows[1].kind,"profile");
    assert.equal(logic.selection(rows,"profile:creative"),"profile:creative");
    assert.equal(logic.moveSelection(rows,"window:1111111111111111",1),"profile:creative");
    assert.equal(logic.moveSelection(rows,"profile:creative",1),"profile:creative");
    assert.equal(logic.selection([],"profile:creative"),"");
    assert.equal(logic.combinedRows("blender","profile",sample(),live()).length,1);
    assert.equal(logic.combinedRows("krita","all",sample(),live()).some(r=>r.kind==="window"),false);
    assert.equal(logic.combinedRows("x".repeat(129),"all",sample(),live()).length,0);
    assert.equal(logic.safeLabel("a\u202eb"),"a\ufffdb");
});
test("only allowlisted routes with bounded targets are emitted",()=>{
    assert.equal(logic.route({kind:"tool",tab:"window-search"},"blender").query,"");
    assert.equal(logic.route({kind:"tool",tab:"color"},"").tab,"color");
    assert.equal(logic.route({kind:"tool",tab:"exec"},""),null);
    assert.equal(logic.route({kind:"workspace",workspace:10},""),null);
    assert.equal(logic.route({kind:"workspace",workspace:3},"").workspace,3);
    assert.equal(logic.route({kind:"profile",name:"../escape"},""),null);
    assert.equal(logic.route({kind:"profile",name:""},"").name,"");
    assert.equal(logic.route({kind:"window",index:0},""),null);
});

test("query plan preserves original relevance across mixed script and delimiter inputs",()=>{
    const Search=require("./qml_js_loader")("WindowSearchLogic.js");
    const initials="ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ";
    function fold(s){return s.toLowerCase();}
    function koreanInitials(s) {
    return Array.from(s).map(c=>{
        const n=c.charCodeAt(0)-0xac00;
        return n>=0&&n<11172?initials[Math.floor(n/588)]:c;
    }).join("");
}

    function tokenScore(field,token) {
    if (field===token) return 100;
    if (field.startsWith(token)) return 85;
    if (field.split(/[\s._\-\/]+/).includes(token)) return 75;
    if (field.includes(token)) return 65;
    const compact=s=>s.replace(/[\s._\-\/]+/g,"");
    const t=compact(token);
    if (t&&compact(field).includes(t)) return 50;
    if (Array.from(token).every(c=>initials.includes(c))&&koreanInitials(field).includes(token)) return 45;
    return 0;
}
function reference(query,fields) {
    const terms=Search.queryTokens(fold(query));
    const prepared=fields.map(fold);
    let score=0;
    for (const t of terms) {
        const best=Math.max(0,...prepared.map(field=>tokenScore(field,t)));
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
        assert.equal(logic.rank(query,fields),reference(query,fields),JSON.stringify({query,fields}));
    }
    // Exact matches must still beat earlier prefixes, compact and initial matches.
    assert.equal(logic.rank("blender",["blender project","b-l-e-n-d-e-r","Blender"]),100);
    assert.equal(logic.rank("blender krita",["Blender","Krita"]),200);
    assert.equal(logic.rank("","".split("")),0);
});
