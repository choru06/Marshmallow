// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const {test} = require("node:test");
const {canonicalUri,matches,snapshot,current} = require("./qml_js_loader.js")("RecentOpenLogic.js");

test("canonical encoding matches Python pathlib for literal Linux paths",()=>{
    const cases = [
        ["/","file:///"],
        ["/home/한글 #100%.blend","file:///home/%ED%95%9C%EA%B8%80%20%23100%25.blend"],
        ["/a/!'()*~.txt","file:///a/%21%27%28%29%2A~.txt"],
        ["/a/Cafe\u0301","file:///a/Cafe%CC%81"],
        ["/a/CAFÉ","file:///a/CAF%C3%89"],
        ["/a/%2F","file:///a/%252F"],
        ["/a/\\name","file:///a/%5Cname"],
        ["/a/😀","file:///a/%F0%9F%98%80"]
    ];
    for (const [path,uri] of cases) {
        assert.equal(canonicalUri(path),uri);
        assert.equal(matches(path,uri),true);
    }
});
test("only the exact canonical URI owns the selected literal path",()=>{
    for (const other of ["file:///a/other","file:///a/Model","file:///a/%6Dodel",
        "file:///a%2Fmodel","file:///a/./model","file:///a/x/../model",
        "file:///a/model?","file:///a/model#","file://localhost/a/model",
        "file:////a/model","file:///a/model%00","https://example.invalid/a/model"])
        assert.equal(matches("/a/model",other),false,other);
    for (const invalid of [null,"","relative","//remote/x","/a//b","/a/../b","/a/./b",
        "/a/b/","/a/\0","/a/\u202e","/a/\ud800"]) {
        assert.equal(canonicalUri(invalid),"");
        assert.equal(matches(invalid,""),false);
    }
    assert.equal(matches("/a/Cafe\u0301","file:///a/Caf%C3%A9"),false);
    assert.equal(matches("/a/%2F","file:///a/%2F"),false);
});
test("request owns row identity, exact path, search generation and permission",()=>{
    const row = {id:"a".repeat(64),name:"model",folder:"/a",canOpen:true};
    const intent = snapshot(row,"file",3,"model","/a/model");
    assert.ok(intent);
    assert.equal(current(intent,[row],3,"model"),true);
    assert.equal(current(intent,[{...row}],3,"model"),false);
    assert.equal(current(intent,[],3,"model"),false);
    assert.equal(current(intent,[row],4,"model"),false);
    assert.equal(current(intent,[row],3,"other"),false);
    row.canOpen=false;
    assert.equal(current(intent,[row],3,"model"),false);
    assert.equal(snapshot(row,"file",3,"model","/a/model"),null);
    assert.ok(snapshot(row,"folder",3,"model","/a"));
    assert.equal(snapshot(row,"folder",3,"model","/a/../b"),null);
});
