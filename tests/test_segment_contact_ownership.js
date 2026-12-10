// SPDX-License-Identifier: MIT
const test=require("node:test"),assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/Segmented.qml"),"utf8");
const Geometry=new Function(fs.readFileSync(path.join(__dirname,"../companion-shell/SegmentGeometry.js"),"utf8").replace(/^\.pragma library\s*$/m,"")+"\nreturn {choiceIntent,matchesChoice,wrap};")();
function fixture(){
    const writes=[],focus=[];
    const s={Geometry,Qt:{TabFocusReason:1},options:[["a","A"],["b","B"],["c","C"]],
        current:"c",choiceRevision:0,choiceAdmitting:null,choiceDispatching:false,choicePresented:()=>true};
    const buttons=s.options.map((modelData,index)=>({modelData,index,enabled:true,visible:true,
        choiceArmed:false,heldChoice:null,forceActiveFocus(){focus.push(index)}}));
    s.choices={count:buttons.length,itemAt:i=>buttons[i]};
    s.chosen=value=>writes.push(value);
    const names=["captureChoice","acceptChoice","chooseIndex","anyChoiceArmed","beginChoice","applyChoice","finishChoice","cancelChoice"];
    const code=names.map(name=>source.match(new RegExp("^    function "+name+"\\([^]*?\\n    }","m"))?.[0]||"").join("\n");
    Object.assign(s,new Function("scope","with(scope){"+code+";return {"+names.map(n=>n+":typeof "+n+"==='function'?"+n+":null").join(",")+"}}")(s));
    for(const button of buttons){
        const clear=source.match(/                function clearChoice\(\) \{([^]*?)\n                }/)[1];
        button.clearChoice=new Function("scope","with(scope){return function(){"+clear+"}}")(button);
        const press=source.match(/                onPressed: (.*)/)[1];
        const click=source.match(/                onClicked: (.*)/)[1];
        const body=(name,line)=>line==="{"?source.match(new RegExp("                on"+name+": \\{([^]*?)\\n                }"))[1]:line;
        for(const [name,line] of [["Pressed",press],["Clicked",click]]){
            button[name.toLowerCase()]=new Function("track","option","with(option){return function(){"+body(name,line)+"}}")(s,button);
        }
    }
    return {s,buttons,writes,focus,press:i=>buttons[i].pressed(),click:i=>buttons[i].clicked()};
}
test("held pointer owns keyboard navigation and focus",()=>{
    const f=fixture();f.press(0);f.s.chooseIndex(1);
    assert.deepEqual(f.writes,[]);assert.deepEqual(f.focus,[]);
    f.click(0);assert.deepEqual(f.writes,["a"]);
    f.s.chooseIndex(1);assert.deepEqual(f.writes,["a","b"]);
});
test("accessibility action on a peer cannot steal a held selection",()=>{
    const f=fixture();f.press(0);
    assert.equal(f.s.acceptChoice(f.buttons[1],f.s.captureChoice(f.buttons[1])),false);
    assert.deepEqual(f.writes,[]);f.click(0);assert.deepEqual(f.writes,["a"]);
});
for(const order of [[0,1],[1,0]])test("two simultaneous contacts reject both releases "+order,()=>{
    const f=fixture();f.press(0);f.press(1);f.click(order[0]);f.click(order[1]);
    assert.deepEqual(f.writes,[]);
    f.press(0);f.click(0);assert.deepEqual(f.writes,["a"]);
});
test("reentrant key during terminal clear cannot replace selection",()=>{
    const f=fixture();f.press(0);const original=f.buttons[0].clearChoice;
    f.buttons[0].clearChoice=()=>{original();f.s.chooseIndex(1)};
    f.click(0);assert.deepEqual(f.writes,["a"]);assert.deepEqual(f.focus,[]);
});
test("reentrant dispatch cannot emit a second choice even before settings acknowledgement",()=>{
    const f=fixture();f.press(0);
    let reentered=false;f.s.chosen=value=>{f.writes.push(value);if(!reentered){reentered=true;f.s.acceptChoice(f.buttons[1],f.s.captureChoice(f.buttons[1]))}};
    f.click(0);assert.deepEqual(f.writes,["a"]);
});
test("ordinary keyboard, direct activation and no-op selection are preserved",()=>{
    const f=fixture();f.s.chooseIndex(1);f.click(0);f.click(2);
    assert.deepEqual(f.writes,["b","a"]);assert.deepEqual(f.focus,[1]);
});

for(const field of ["choiceArmed","heldChoice"])test("cancel during "+field+" admission cannot re-arm",()=>{
    const f=fixture(),b=f.buttons[0];let value=b[field],fired=false;
    Object.defineProperty(b,field,{get(){return value},set(v){value=v;if(v&&!fired){fired=true;f.s.cancelChoice(b)}}});
    f.press(0);assert.equal(fired,true);assert.equal(b.choiceArmed,false);
    assert.equal(b.heldChoice,null);assert.deepEqual(f.writes,[]);
    f.s.chooseIndex(1);assert.deepEqual(f.writes,["b"]);
});
test("cancel during admission-state publication cannot re-arm",()=>{
    const f=fixture(),b=f.buttons[0];let value=f.s.choiceAdmitting,fired=false;
    Object.defineProperty(f.s,"choiceAdmitting",{get(){return value},set(v){value=v;if(v&&!fired){fired=true;f.s.cancelChoice(b)}}});
    f.press(0);assert.equal(fired,true);assert.equal(b.choiceArmed,false);
    assert.equal(b.heldChoice,null);assert.deepEqual(f.writes,[]);
    f.s.chooseIndex(1);assert.deepEqual(f.writes,["b"]);
});
