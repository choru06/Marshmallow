// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict"),test=require("node:test"),fs=require("node:fs"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/DisplayIdentifyState.qml"),"utf8");
const Logic=require("./qml_js_loader")("standalone/StandaloneLogic.js");
function fixture(){
    const a={name:"DP-1",x:0,y:0,width:1280,height:720},b={name:"DP-2",x:1280,y:0,width:1280,height:720};
    const s={screens:[a,b],allowed:true,owner:"",ownerScreen:null,snapshotRows:[],snapshotKey:"",snapshotScreens:[],
        expiry:{running:false,restart(){this.running=true},stop(){this.running=false}}};
    const names=["sameScreens","begin","cancel","rowFor"].filter(n=>source.includes("    function "+n+"("));
    const functions=names.map(n=>{const i=source.indexOf("    function "+n+"(");return source.slice(i,source.indexOf("\n    }",i)+6)}).join("\n");
    Object.assign(s,new Function("s","with(s){"+functions+";return {"+names.join(",")+"};}")(s));
    Object.defineProperties(s,{rows:{get:()=>Logic.displayIdentificationRows(s.screens)},topologyKey:{get:()=>JSON.stringify(s.rows)},
        active:{get:()=>s.allowed&&s.owner!==""&&s.snapshotKey===s.topologyKey&&(!s.sameScreens||s.sameScreens(s.snapshotScreens,s.screens))}});
    function replace(screens){
        const oldKey=s.topologyKey;s.screens=screens;
        if(s.owner!==""&&(oldKey!==s.topologyKey||(s.sameScreens&&!s.sameScreens(s.snapshotScreens,s.screens))))s.cancel();
    }
    return {a,b,s,replace};
}
test("identical geometry is not proof of a surviving output",()=>{
    const {a,b,s,replace}=fixture();assert.equal(s.begin(a.name,a),true);
    replace([b,a]);assert.equal(s.active,true);
    const next={...a};replace([next,b]);
    assert.equal(s.active,false);assert.equal(s.rowFor(a.name),null);
    assert.equal(s.begin(a.name,a),false);assert.equal(s.begin(next.name,next),true);
    assert.equal(s.cancel(a.name,a),false);assert.equal(s.active,true);
    assert.equal(s.cancel(next.name,next),true);assert.equal(s.expiry.running,false);
});
test("legacy explicit owner names still support restart and cancellation",()=>{
    const {a,b,s,replace}=fixture();assert.equal(s.begin(a.name),true);
    assert.equal(s.begin(b.name),true);assert.equal(s.cancel(a.name),false);
    replace([a]);assert.equal(s.active,false);assert.equal(s.expiry.running,false);
});
