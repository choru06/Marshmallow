// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const {test}=require("node:test");
const policy=require("./qml_js_loader")("app-icons/IconPolicy.js");
const plain=v=>JSON.parse(JSON.stringify(v));
const entry={id:"editor",icon:"text-editor.svg"};
const original={"text-editor":"file:///original.svg","/local.svg":"file:///local.svg"};
const override={editor:"file:///custom.svg"};
const pack={"text-editor":"file:///pack.svg",editor:"file:///by-id.svg"};
function result(mode,app=entry,orig=original,custom=override,p=pack) {
    return plain(policy.resolve(app,"","application-x-executable",mode,orig,custom,p));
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
