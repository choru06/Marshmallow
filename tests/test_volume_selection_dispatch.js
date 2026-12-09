// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict"),test=require("node:test"),fs=require("node:fs"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/VolumeState.qml"),"utf8");
function fixture(kind){
    const C=kind[0].toUpperCase()+kind.slice(1), first={id:1},second={id:2}, nodes=kind==="source"?"sourceNodes":"outputNodes";
    const preference="preferredDefaultAudio"+C, busy=kind+"SelectionBusy",selector=kind==="source"?"selectSource":"selectOutputNode";
    const s={Pipewire:{ready:true,[preference]:null},outputSelectionAvailable:true,[kind]:first,[nodes]:[first,second],
        [busy]:false,["pending"+C]:null,[kind+"SelectionMessage"]:"",selectionGate:{source:null,sink:null},
        [kind+"SelectionDeadline"]:{running:false,restart(){this.running=true},stop(){this.running=false}}};
    const names=[kind+"SelectionLive","finish"+C+"Selection","observe"+C+"Selection",selector].filter(n=>source.includes("    function "+n+"("));
    const funcs=names.map(n=>{const i=source.indexOf("    function "+n+"(");return source.slice(i,source.indexOf("\n    }",i)+6)}).join("\n");
    Object.assign(s,new Function("s","with(s){"+funcs+";return {"+names.join(",")+"};}")(s));
    const observe=()=>s["observe"+C+"Selection"]();
    return {s,first,second,nodes,preference,busy,selector,observe};
}
test("input and output preference is not written after transient device removal",()=>{
    for(const kind of ["source","sink"]){
        const {s,first,second,nodes,preference,busy,selector,observe}=fixture(kind);
        let flag=false;
        Object.defineProperty(s,busy,{get:()=>flag,set:v=>{
            flag=v;if(v){s[nodes]=[first];observe();s[nodes]=[first,second];observe();}
        }});
        assert.equal(s[selector](second),false);
        assert.equal(s.Pipewire[preference],null);assert.equal(s[busy],false);
        assert.equal(s[kind+"SelectionDeadline"].running,false);
    }
});
test("normal requests stay busy until matching observed default",()=>{
    for(const kind of ["source","sink"]){
        const {s,second,preference,busy,selector,observe}=fixture(kind);
        assert.equal(s[selector](second),true);assert.equal(s.Pipewire[preference],second);
        assert.equal(s[busy],true);s[kind]=second;observe();
        assert.equal(s[busy],false);assert.equal(s[kind+"SelectionMessage"],"");
    }
});
test("observed default changes during publication do not need another preference write",()=>{
    for(const kind of ["source","sink"]){
        const {s,second,preference,busy,selector,observe}=fixture(kind);let flag=false;
        Object.defineProperty(s,busy,{get:()=>flag,set:v=>{flag=v;if(v){s[kind]=second;observe();}}});
        assert.equal(s[selector](second),true);assert.equal(s.Pipewire[preference],null);
        assert.equal(s[busy],false);assert.equal(s[kind+"SelectionMessage"],"");
    }
});
