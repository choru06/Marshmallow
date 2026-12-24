// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const test=require("node:test");
const fs=require("node:fs");
const path=require("node:path");
const read=name=>fs.readFileSync(path.join(__dirname,"../companion-shell",name),"utf8");
const Qt={Key_Return:1,Key_Enter:2,Key_Select:3,Key_Space:4,Key_Left:5,Key_Home:6,
    Key_End:7,KeypadModifier:1<<20,NoModifier:0};
const SemanticKeys=new Function("Qt",read("mallow-kit/SemanticKeys.js").replace(/^\.pragma library\s*/m,"")
    +"\nreturn {press,release,buttonGuard:typeof buttonGuard==='function'?buttonGuard:undefined,buttonPress:typeof buttonPress==='function'?buttonPress:undefined,buttonRelease:typeof buttonRelease==='function'?buttonRelease:undefined};")(Qt);
function fixture(name,enabled,on){
    const source=read(name);
    const calls=[];
    const scope={Qt,SemanticKeys,Activation:SemanticKeys,row:{enabled,click(){calls.push("row")}},control:{enabled,click(){calls.push("button")}},
        option:{enabled,on,modelData:["option","선택"]},
        choiceArmed:false,
        track:{options:[["a"],["b"]],chosen(value){calls.push(value)},chooseIndex(i){calls.push(i)},
            captureChoice(b){return b&&b.enabled?b:null},
            acceptChoice(b,intent){if(!intent||!b.enabled)return false;if(!b.on)calls.push(b.modelData[0]);return true}}};
    const start=name!=="Segmented.qml"?source.indexOf("    function handleActivationKey(")
        :source.indexOf("                Keys.onPressed: event => {");
    const end=source.indexOf(name!=="Segmented.qml"?"\n    }":"\n                }",start);
    assert.ok(start>=0&&end>start);
    const body=name!=="Segmented.qml"?source.slice(start,end+6)+"\nreturn handleActivationKey(event);"
        :source.slice(source.indexOf("{",start)+1,end);
    const press=new Function("scope","event","with(scope){"+body+"}");
    const releaseLine=source.match(/^\s*Keys\.onReleased: event => (.*)$/m);
    const release=releaseLine?new Function("scope","event","with(scope){return "+releaseLine[1]+"}"):()=>false;
    return {calls,press:e=>press(scope,e),release:e=>release(scope,e)};
}
test("rows and radio options share Return, Enter and controller Select without repeated activation",()=>{
    for(const name of ["ListRow.qml","Segmented.qml","mallow-kit/MallowAction.qml"])
    for(const key of [Qt.Key_Return,Qt.Key_Enter,Qt.Key_Select,Qt.Key_Space,Qt.Key_Left])
    for(const modifiers of [0,Qt.KeypadModifier,1,Qt.KeypadModifier|1])
    for(const enabled of [false,true]) for(const on of [false,true]) for(const isAutoRepeat of [false,true]){
        const f=fixture(name,enabled,on), event={key,modifiers,isAutoRepeat,accepted:false};
        const semantic=key<=3 && (modifiers===0||modifiers===Qt.KeypadModifier);
        f.press(event);
        assert.equal(event.accepted,key<=3);
        assert.equal(f.calls.length,semantic&&enabled&&!isAutoRepeat&&(name!=="Segmented.qml"||!on)?1:0);
        event.accepted=false;
        f.release(event);
        assert.equal(event.accepted,key<=3);
    }
});
test("radio Home and End retain the navigation path; modified keys are not captured",()=>{
    const f=fixture("Segmented.qml",true,false);
    for(const key of [Qt.Key_Home,Qt.Key_End]){
        const event={key,modifiers:0,isAutoRepeat:false,accepted:false};
        f.press(event);
        assert.equal(event.accepted,true);
        event.modifiers=1;event.accepted=false;
        f.press(event);
        assert.equal(event.accepted,false);
    }
    assert.deepEqual(f.calls,[0,1]);
});

test("shell and native action buttons use the same MallowKit primitive",()=>{
    assert.match(read("TouchButton.qml"), /import "mallow-kit" as Kit/);
    assert.match(read("TouchButton.qml"), /^Kit[.]MallowAction \{/m);
    const native=read("../apps/native/qml/Marshmallow/Kit/MallowButton.qml");
    assert.match(native, /companion-shell\/mallow-kit" as Kit/);
    assert.match(native, /^Kit[.]MallowAction \{/m);
});
