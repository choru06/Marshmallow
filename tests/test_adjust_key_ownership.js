// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const test=require("node:test");
const fs=require("node:fs");
const path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/AdjustRow.qml"),"utf8");
const Qt={Key_Left:1,Key_Right:2,Key_Up:3,Key_Down:4,Key_Home:5,Key_End:6,Key_PageUp:7,Key_PageDown:8,Key_A:9,
    NoModifier:0,ShiftModifier:1,KeypadModifier:2,ControlModifier:4};
function fixture(pointer){
    const scope={Qt,pressed:pointer,pointerArmed:pointer,releasePending:false,pointerInvalidated:false,
        editEpoch:{},keyWriting:false,terminalWriting:false,
        value:1.75,writes:0,commit(){scope.writes++},row:{keyTarget(key,mods,value){
            if(mods&Qt.ControlModifier)return NaN;
            if(key===Qt.Key_Right)return value+0.05;
            if(key===Qt.Key_Left)return value-0.05;
            if(key===Qt.Key_PageUp)return value+0.15;
            return NaN;
        }}};
    scope.slider=scope;
    const names=["ownsPointer","nativeHorizontalKey","handleKeyPress","handleKeyRelease"];
    const funcs=names.map(n=>{
        const i=source.indexOf("            function "+n+"(");
        return i<0?"":source.slice(i,source.indexOf("\n            }",i)+14);
    }).join("\n");
    const oldPress=source.match(/Keys\.onPressed: event => \{([\s\S]*?)\n            \}/);
    const api=new Function("scope","with(scope){"+funcs+";return {press:typeof handleKeyPress==='function'?handleKeyPress:"+
        (oldPress?"function(event){"+oldPress[1]+"}":"()=>{}")+
        ",release:typeof handleKeyRelease==='function'?handleKeyRelease:()=>{}}}")(scope);
    function keyClick(key,modifiers){
        const press={key,modifiers,accepted:false};
        api.press(press);
        // Native fallback documented by QQuickSlider source: Left/Right
        // may modify value; ANY key release clears pressed.
        if(!press.accepted && (key===Qt.Key_Left||key===Qt.Key_Right)){
            scope.pressed=true;
            scope.value+=key===Qt.Key_Right?0.05:-0.05;
        }
        const release={key,modifiers,accepted:false};
        api.release(release);
        if(!release.accepted)scope.pressed=false;
        return {press,release};
    }
    return {scope,keyClick};
}
test("key releases cannot terminate a pointer-owned adjustment",()=>{
    for(const key of [Qt.Key_Left,Qt.Key_Right,Qt.Key_PageUp,Qt.Key_A])
    for(const mods of [0,Qt.ShiftModifier,Qt.ControlModifier,Qt.KeypadModifier]){
        const f=fixture(true);
        f.keyClick(key,mods);
        assert.equal(f.scope.pressed,true);
        assert.equal(f.scope.pointerArmed,true);
        assert.equal(f.scope.value,1.75);
        assert.equal(f.scope.writes,0);
    }
});
test("idle keyboard commits once; invalid modifiers cannot fall through to native arrows",()=>{
    const f=fixture(false);
    f.keyClick(Qt.Key_Right,0);
    assert.equal(f.scope.writes,1);
    assert.equal(f.scope.value,1.8);
    f.keyClick(Qt.Key_Left,Qt.ControlModifier);
    assert.equal(f.scope.writes,1);
    assert.equal(f.scope.value,1.8);
    assert.equal(f.scope.pressed,false);
});
