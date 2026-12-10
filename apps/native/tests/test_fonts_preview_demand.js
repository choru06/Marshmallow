// Execute production QML methods and bindings; the Qt test separately
// verifies actual Text signals, style selection and comparison activation.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const read = name => fs.readFileSync(path.join(__dirname, "../qml", name), "utf8").replace(/\r\n/g, "\n");
const preview = read("FontPreview.qml"), fonts = read("Fonts.qml");
function handler(name) {
    const source = preview.match(new RegExp("^    " + name + ": ([^\\n]+)", "m"))?.[1] || "";
    return new Function("state", "with(state) {" + source + "}");
}
function model(active) {
    const s = {previewEnabled:active, stylesReady:false, stylesDirty:true,
        family:"Alpha", styles:[], selectedStyle:"", styleFamily:"", coverage:{available:false}, reads:[],
        host:{fontStyles(name){s.reads.push(name);return name==="Alpha"?["Regular","Bold"]:["Book","Italic"];}}};
    for (const name of ["clearCoverage","refreshStyles","invalidateStyles"]) {
        const code=preview.match(new RegExp("    function " + name + "\\([^\\n]*\\) \\{(?:[^\\n]*\\}|[\\s\\S]*?\\n    \\})"))?.[0];
        if (code) s[name]=new Function("state","with(state){return ("+code+");}")(s);
    }
    s.familyChanged=()=>handler("onFamilyChanged")(s);
    s.complete=()=>handler("Component.onCompleted")(s);
    s.toggle=enabled=>{s.previewEnabled=enabled;handler("onPreviewEnabledChanged")(s);};
    s.catalogChanged=()=>new Function("panel",preview.match(/function onFontsChanged\(\) \{([\s\S]*?)\n        \}/)[1])(s);
    return s;
}
function blockFor(source, marker, end) {
    const start=source.indexOf(marker);
    assert.ok(start>=0,marker);
    return source.slice(start,source.indexOf(end,start));
}
function binding(block,name) {
    const expression=block.match(new RegExp("^\\s*"+name.replaceAll(".","\\.")+": ([^\\n]+)","m"))?.[1];
    assert.ok(expression,name);
    return new Function("root","panel","specimenA","specimenB","qsTr","return "+expression);
}
test("hidden preview defers style queries and retains the chosen style",()=>{
    const s=model(false);s.familyChanged();s.complete();
    assert.deepEqual(s.reads,[]);
    s.toggle(true);
    assert.deepEqual(s.reads,["Alpha"]);
    assert.equal(s.selectedStyle,"Regular");
    s.selectedStyle="Bold";
    s.toggle(false);s.toggle(true);
    assert.deepEqual(s.reads,["Alpha"]);
    assert.equal(s.selectedStyle,"Bold");
    s.toggle(false);s.catalogChanged();s.catalogChanged();
    assert.deepEqual(s.reads,["Alpha"]);
    s.toggle(true);
    assert.deepEqual(s.reads,["Alpha","Alpha"]);
    assert.equal(s.selectedStyle,"Bold");
    s.toggle(false);s.family="Beta";s.familyChanged();
    assert.deepEqual(s.reads,["Alpha","Alpha"]);
    s.toggle(true);
    assert.deepEqual(s.reads,["Alpha","Alpha","Beta"]);
    assert.equal(s.selectedStyle,"Book");
});
test("initial active preview queries once even when family changes before completion",()=>{
    const s=model(true);s.familyChanged();s.complete();
    assert.deepEqual(s.reads,["Alpha"]);
    s.catalogChanged();
    assert.deepEqual(s.reads,["Alpha","Alpha"]);
});
test("unavailable glyph coverage is not republished on every edit",()=>{
    const s=model(false), unavailable=s.coverage;
    for(let i=0;i<512;i++)s.clearCoverage();
    assert.equal(s.coverage,unavailable);
    s.coverage={available:true,missing:1};s.clearCoverage();
    assert.equal(s.coverage.available,false);
    const reset=s.coverage;s.clearCoverage();assert.equal(s.coverage,reset);
});
test("inactive preview keeps text and font bindings constant",()=>{
    const block=blockFor(preview,"id: specimen","Accessible.name:");
    const names=["text","font.family","font.styleName","font.pixelSize"];
    const read=panel=>names.map(n=>binding(block,n)(null,panel,null,null,s=>s));
    const panel={previewEnabled:false,family:"Alpha",sample:"한글",selectedStyle:"Bold",previewSize:36};
    const initial=read(panel);
    assert.deepEqual(initial,["","","",12]);
    for(let i=0;i<512;i++){
        Object.assign(panel,{sample:"한글".repeat(i%128),previewSize:12+i%85,family:i%2?"Alpha":"Beta",selectedStyle:i%2?"Bold":"Book"});
        assert.deepEqual(read(panel),initial);
    }
    panel.previewEnabled=true;
    assert.deepEqual(read(panel),[panel.sample,panel.family,panel.selectedStyle,panel.previewSize]);
});
test("pairing stays dormant until requested and preserves first-line/body semantics",()=>{
    const card=blockFor(fonts,"visible: root.pairing","\n                        }\n                    }\n                }");
    const blocks=Array.from(card.matchAll(/Text \{\n\s+(?:objectName:[^\n]+\n\s+)?Layout.fillWidth: true\n([\s\S]*?)wrapMode: Text.WrapAnywhere/g)).map(x=>x[1]);
    assert.equal(blocks.length,2);
    const names=["text","font.family","font.styleName","font.pixelSize"];
    const read=root=>blocks.map(b=>names.map(n=>binding(b,n)(root,null,{selectedStyle:"Bold"},{selectedStyle:"Book"},s=>s)));
    const root={pairing:false,sample:"Title\nBody",familyA:"Alpha",familyB:"Beta",previewSize:36};
    Object.defineProperty(root,"pairingBreak",{get:()=>root.pairing?root.sample.indexOf("\n"):-1});
    const inactive=[["","","",12],["","","",12]];
    assert.deepEqual(read(root),inactive);
    for(let i=0;i<512;i++){
        root.sample="한글".repeat(i%100)+"\n"+i;
        root.previewSize=12+i%85;
        assert.deepEqual(read(root),inactive);
    }
    root.pairing=true;
    for(const sample of ["Title\nBody\n","Only one line","\nBody","Line\n",""]){
        root.sample=sample;
        const values=read(root);
        assert.equal(values[0][0],sample.split("\n")[0]);
        if(sample.includes("\n"))assert.equal(values[1][0],sample.split("\n").slice(1).join("\n"));
        else assert.ok(values[1][0].includes("글꼴 조합"));
        assert.deepEqual(values[0].slice(1),["Alpha","Bold",root.previewSize]);
        assert.deepEqual(values[1].slice(1),["Beta","Book",Math.max(12,Math.round(root.previewSize*.48))]);
    }
});
