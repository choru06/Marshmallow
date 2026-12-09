// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const fs=require("node:fs"),path=require("node:path"),vm=require("node:vm");
const {test}=require("node:test");
const logic=vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname,"../companion-shell/DesktopNavigatorLogic.js"),"utf8").replace(/^\.pragma library\s*/m,""),logic);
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

test("compiled scoring preserves exact rank, duplicate terms and punctuation",()=>{
    function reference(query,fields) {
        const tokens=query.trim().toLowerCase().split(/\s+/).filter(Boolean);
        const values=fields.map(v=>String(v).toLowerCase());
        let score=0;
        for(const t of tokens) {
            let best=0;
            for(const v of values) {
                const compact=v.replace(/[\s._-]/g,""),needle=t.replace(/[\s._-]/g,"");
                best=Math.max(best,v===t?100:v.startsWith(t)?85:v.includes(t)?65:
                    needle&&compact.includes(needle)?50:/^[ㄱ-ㅎ]+$/.test(t)&&logic.initials(v).includes(t)?45:0);
            }
            if(!best)return -1;
            score+=best;
        }
        return score;
    }
    const fields=["org.blender.Blender","Blender","창 검색","작업 환경","café","ＡＢＣ","file_02","", "a-b"];
    const queries=["","blender","blender blender","orgblender","ㅊ ㄱㅅ","ㅈㅇ","ㄱ","file02","_","-","a.b","café","abc","none"];
    for(const q of queries) for(let i=0;i<fields.length;i++) for(let j=i;j<fields.length;j++) {
        const values=[fields[i],fields[j]];
        assert.equal(logic.localScore(q,values),reference(q,values),JSON.stringify([q,values]));
    }
});
