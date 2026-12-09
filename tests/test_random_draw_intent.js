// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const source = fs.readFileSync(path.join(__dirname,"../companion-shell/RandomTool.qml"),"utf8");
function fixture() {
    const s={drawGeneration:0,drawing:false,draws:0,result:null,announcement:"result",
        calls:[],announcements:0,plays:0,
        drawInputs:{mode:"numbers",min:"1",max:"9",count:"1",repeats:false,rng:()=>0},
        RandomPick:{},resultEntry:{replay(){s.plays++}},Accessible:{announce(){s.announcements++}}};
    for(const key of ["pickNumbers","shuffleItems","groupItems","pickItems","flipCoins","rollDice"])
        s.RandomPick[key]=(...args)=>{s.calls.push([key,...args]);return {ok:true,text:key}};
    const ctx=vm.createContext(s);
    for(const name of ["drawIntent","draw"]){
        const line=source.match(new RegExp("^    function "+name+"\\([^\\n]*\\) \\{[^\\n]*\\} *$","m"));
        const block=source.match(new RegExp("^( +)function "+name+"\\([^]*?\\n\\1}","m"));
        assert.ok(line||block,name);vm.runInContext((line||block)[0],ctx);
    }
    return s;
}
test("stale, hidden or already active draw cannot consume randomness",()=>{
    const s=fixture(),held=s.drawIntent();
    s.drawGeneration+=2;
    assert.equal(s.draw(held),false);
    const fresh=s.drawIntent();
    const input=s.drawInputs;s.drawInputs=null;
    assert.equal(s.draw(fresh),false);
    s.drawInputs=input;s.drawing=true;
    assert.equal(s.draw(s.drawIntent()),false);
    assert.equal(s.calls.length,0);assert.equal(s.draws,0);
    s.drawing=false;assert.equal(s.draw(s.drawIntent()),true);
    assert.equal(s.calls.length,1);assert.equal(s.draws,1);
    assert.equal(s.announcements,1);assert.equal(s.plays,1);
});
test("every active recipe dispatches exactly the frozen arguments",()=>{
    for(const [mode,itemAction,chance,expected] of [
        ["numbers","","","pickNumbers"],["items","order","","shuffleItems"],
        ["items","groups","","groupItems"],["items","pick","","pickItems"],
        ["chance","","coin","flipCoins"],["chance","","dice","rollDice"]]){
        const s=fixture();s.drawInputs={...s.drawInputs,mode,itemAction,chance,items:"a,b",sides:12,deduplicate:true};
        assert.equal(s.draw(s.drawIntent()),true);assert.equal(s.calls[0][0],expected);
        assert.equal(s.calls.length,1);assert.equal(s.draws,1);assert.equal(s.announcements,1);
    }
});
test("a reentrant or changed recipe cannot publish a late result",()=>{
    const s=fixture();
    s.RandomPick.pickNumbers=()=>{assert.equal(s.draw(),false);s.drawGeneration++;return {ok:true}};
    assert.equal(s.draw(s.drawIntent()),false);
    assert.equal(s.result,null);assert.equal(s.draws,0);assert.equal(s.announcements,0);
    assert.equal(s.drawing,false);
});
