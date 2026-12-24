// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const {test}=require("node:test");
const policy=require("./qml_js_loader")("app-icons/IconPolicy.js");
const plain=v=>JSON.parse(JSON.stringify(v));
const entry={id:"editor",icon:"text-editor.svg"};
const original={"text-editor":"file:///original.svg","/local.svg":"file:///local.svg"};
const override={editor:"file:///custom.svg"};
const pack={"text-editor":"file:///pack.svg",editor:"file:///by-id.svg"};
function result(mode,app=entry,orig=original,custom=override,p=pack,overlay=false) {
    return plain(policy.resolve(app,"","application-x-executable",mode,orig,custom,p,overlay));
}
test("icon sources are independent and non-destructive",()=>{
    assert.equal(result("custom").file,override.editor);
    assert.equal(result("original").file,original["text-editor"]);
    assert.deepEqual(result("system"),{file:"",name:"text-editor.svg"});
    assert.equal(result("pack").file,pack["text-editor"]);
    assert.equal(result("pack",entry,original,override,{}).file,original["text-editor"]);
    assert.equal(result("custom").file,override.editor);
    assert.equal(policy.overrideFor("system",override,"editor"),"");
});
test("direct local artwork, branded defaults and prototype names keep safe fallback",()=>{
    const direct={id:"editor",icon:"/local.svg"};
    assert.equal(result("pack",direct).file,pack.editor);
    assert.equal(result("system",direct).file,original["/local.svg"]);
    assert.deepEqual(result("pack",{id:"missing",icon:"/missing.svg"},original,override,{}),
        {file:"",name:"application-x-executable"});
    const kde={id:"org.kde.editor",icon:"text-editor"};
    assert.deepEqual(result("custom",kde),{file:"",name:"text-editor"});
    assert.equal(result("original",kde).file,original["text-editor"]);
    assert.equal(result("pack",kde).file,pack["text-editor"]);
    assert.equal(policy.ownPath(Object.create({editor:"inherited"}),"editor"),"");
    assert.equal(policy.ownPath({editor:123},"editor"),"");
    assert.equal(policy.ownPath({},"__proto__"),"");
});
test("a pack or system base can independently layer the user's own artwork",()=>{
    for(const mode of ["pack","original","system"]) {
        assert.equal(result(mode,entry,original,override,pack,true).file,override.editor);
        assert.equal(result(mode,entry,original,{},pack,true).file,result(mode,entry,original,{},pack,false).file);
    }
    assert.equal(policy.overrideFor("pack",override,"editor",true),override.editor);
    assert.equal(policy.overrideFor("pack",override,"editor",false),"");
});
test("only bounded local file maps can replace the current pack",()=>{
    assert.equal(policy.validPack(pack),true);
    assert.equal(policy.validPack({}),true);
    for(const bad of [null,[],{"":"file:///a.svg"},{"../a":"file:///a.svg"},{editor:"https://example.com/a.svg"},
        {editor:"file://host/a.svg"},{editor:1},Object.fromEntries(Array.from({length:4097},(_,i)=>["icon"+i,"file:///a.svg"]))])
        assert.equal(policy.validPack(bad),false);
});
test("Marshmallow artwork uses per-app XDG names without overriding user or pack picks", () => {
    for (const app of ["files", "notes", "photos"]) {
        const id = "org.marshmallow." + app;
        const entry = {id, icon: id};
        const fallback = {[id]: "file:///hicolor/" + id + ".png"};
        const custom = {[id]: "file:///own/" + app + ".svg"};
        const pack = {[id]: "file:///pack/" + app + ".svg"};
        assert.equal(result("custom", entry, fallback, {}, {}).file, fallback[id]);
        assert.deepEqual(result("custom", entry, {}, {}, {}), {file: "", name: id});
        assert.deepEqual(result("system", entry, fallback, custom, pack), {file: "", name: id});
        assert.equal(result("original", entry, fallback, custom, pack).file, fallback[id]);
        assert.equal(result("custom", entry, fallback, custom, pack).file, custom[id]);
        assert.equal(result("pack", entry, fallback, custom, pack).file, pack[id]);
    }
});
