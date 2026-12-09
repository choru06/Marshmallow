// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname,"../companion-shell/MediaSeekBar.qml"),"utf8");

// Exercise the production QML key filter. The native fallback models Qt
// 6.10's horizontal Slider: arrows step and any key release clears pressed.
// Real Qt input is independently covered in tst_media.qml.
const Qt={Key_Left:1,Key_Right:2,Key_Home:3,Key_End:4,Key_Escape:5,Key_A:6,
    Key_PageUp:7,NoModifier:0,KeypadModifier:8,ControlModifier:16,ShiftModifier:32};
function fixture(source,physical=false,mirrored=false) {
    const calls=[];
    const s={Qt,pressed:physical,keyOwner:0,physicalContact:{active:physical},
        value:30,mirrored,progress:{editing:physical,invalidated:false,draft:physical?120:30,duration:240,
            canInteractNow(){return true},cancelEdit(){this.invalidated=true;return true},
            jumpTo(value){if(this.editing||s.pressed)return false;calls.push(value);return true}}};
    function compile(name,handler) {
        const method=source.match(new RegExp("^        function "+name+"\\([^]*?\\n        }","m"));
        const prior=source.match(new RegExp("^        Keys.on"+handler+": event => \\{([^]*?)\\n        }","m"));
        if(method)return method[0];
        if(prior)return "function "+name+"(event){"+prior[1]+"}";
        throw Error("no handler "+name);
    }
    const helpers=["ownsPointer","horizontalKey","retireKeyboardForPointer"].map(name=>{
        const m=source.match(new RegExp("^        function "+name+"\\([^]*?\\n        }","m"));
        return m?m[0]:"function "+name+"(){}";
    });
    const code=[...helpers,compile("handleKeyPress","Pressed"),compile("handleKeyRelease","Released")].join("\n");
    Object.assign(s,Function("scope","with(scope){"+code+"\nreturn {ownsPointer,horizontalKey,retireKeyboardForPointer,handleKeyPress,handleKeyRelease};}")(s));
    function finish(){
        s.pressed=false;
        if(s.progress.editing&&!s.progress.invalidated)calls.push(s.progress.draft);
        s.progress.editing=false;s.progress.invalidated=false;
    }
    function send(press,key,modifiers=0,isAutoRepeat=false){
        const e={key,modifiers,isAutoRepeat,accepted:false};
        s[press?"handleKeyPress":"handleKeyRelease"](e);
        if(!e.accepted){
            if(!press)finish();
            else if(key===Qt.Key_Left||key===Qt.Key_Right){
                if(!s.pressed){s.pressed=true;s.progress.editing=true;}
                s.progress.draft+=((key===Qt.Key_Right)!==s.mirrored?1:-1)*10;
            }
        }
        return e.accepted;
    }
    return {s,calls,send,click:(key,mods=0)=>{send(true,key,mods);send(false,key,mods)},
        releasePointer(){s.physicalContact.active=false;finish()}};
}
test("unrelated key releases cannot terminate an active scrub",()=>{
    const f=fixture(source,true);
    for(const key of [Qt.Key_A,Qt.Key_PageUp,Qt.Key_Left,Qt.Key_Right,Qt.Key_End,Qt.Key_Home]){
        f.click(key);assert.equal(f.s.pressed,true);
        assert.equal(f.s.progress.draft,120);assert.equal(f.calls.length,0);
    }
    f.releasePointer();assert.deepEqual(f.calls,[120]);
});
test("native keyboard step is retained in both layout directions",()=>{
    for(const mirrored of [false,true]){
        const f=fixture(source,false,mirrored);
        f.click(Qt.Key_Right);
        assert.deepEqual(f.calls,[mirrored?20:40]);
        assert.equal(f.s.pressed,false);
    }
});
test("only the initiating key may finish the native keyboard edit",()=>{
    const f=fixture(source);
    f.send(true,Qt.Key_Right);
    for(const key of [Qt.Key_Left,Qt.Key_A,Qt.Key_PageUp,Qt.Key_End]){
        f.click(key);assert.equal(f.s.pressed,true);assert.equal(f.calls.length,0);
    }
    f.send(false,Qt.Key_Right);assert.deepEqual(f.calls,[40]);
});
test("auto-repeat previews but commits only on real release",()=>{
    const f=fixture(source);
    f.send(true,Qt.Key_Right);
    for(let n=0;n<5;n++){
        f.send(false,Qt.Key_Right,0,true);
        f.send(true,Qt.Key_Right,0,true);
        assert.equal(f.calls.length,0);
    }
    f.send(false,Qt.Key_Right);assert.deepEqual(f.calls,[90]);
    f.send(true,Qt.Key_Right,0,true);
    assert.equal(f.s.pressed,false);
});
test("modified native arrows do not start an accidental seek",()=>{
    const f=fixture(source);
    f.click(Qt.Key_Right,Qt.ControlModifier);
    f.click(Qt.Key_Left,Qt.ShiftModifier);
    assert.deepEqual(f.calls,[]);
    assert.equal(f.s.pressed,false);
});
test("pointer takeover retires the keyboard transaction",()=>{
    const f=fixture(source);
    f.send(true,Qt.Key_Right);
    f.s.physicalContact.active=true;f.s.retireKeyboardForPointer();
    f.send(false,Qt.Key_Right);
    assert.equal(f.s.pressed,true);assert.equal(f.calls.length,0);
    f.releasePointer();assert.deepEqual(f.calls,[]);
    f.click(Qt.Key_Right);assert.equal(f.calls.length,1);
});
test("Escape invalidates without releasing a physical contact",()=>{
    const f=fixture(source,true);
    f.click(Qt.Key_Escape);
    assert.equal(f.s.pressed,true);assert.equal(f.s.progress.invalidated,true);
    f.click(Qt.Key_A);assert.equal(f.s.pressed,true);
    f.releasePointer();assert.deepEqual(f.calls,[]);
});
