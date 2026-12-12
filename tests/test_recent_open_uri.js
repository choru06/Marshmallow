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

// Run the actual Launcher methods. Property notifications, timer and bridge
// transport are synchronous doubles; Qt/Wayland behavior is tested separately.
const fs = require("node:fs"), path = require("node:path");
const load = require("./qml_js_loader.js");
const qml = fs.readFileSync(path.join(__dirname,"../companion-shell/Launcher.qml"),"utf8");
const begin = qml.indexOf("    // Read existing XBEL"), end = qml.indexOf("    // The scoped search",begin);
assert.ok(begin >= 0 && end > begin);
const section = qml.slice(begin,end);
const methods = Array.from(section.matchAll(/^    function (\w+)\([^]*?\n    }/gm));
assert.ok(methods.some(m=>m[1]==="finishRecentOperation"));
const busy = new Function("library","recentDelay","recentRequest","with(library){return "+section.match(/readonly property bool recentSearchBusy: ([^\n]+)/)[1]+";}");
function recentFixture() {
    const row = {id:"a".repeat(64),name:"model.blend",folder:"/work",canOpen:true};
    const calls=[], opened=[];
    const library={recentRows:[],recentMessage:"",recentGeneration:0,recentLoaded:false,recentFailed:false,
        recentOperation:null,recentGate:{launching:false,resetting:0},recentQuery:"model",recentSearching:true,
        stateModel:{page:"apps"},openRecentUri(uri){opened.push(uri);return true;}};
    const recentDelay={running:false,stop(){this.running=false;},restart(){this.running=true;}};
    const recentRequest={running:false,accept:true,start(args){
        if(this.running||!this.accept)return false;
        calls.push(args);this.running=true;return true;
    }};
    const search={inputMethodComposing:false};
    const context=new Proxy({library,recentDelay,recentRequest,search,Logic:load("LauncherLogic.js"),
        FileView:load("RecentFileView.js"),RecentOpen:load("RecentOpenLogic.js"),Quickshell:{shellPath:file=>file}}, {
        has(t,k){return k in t||k in library;},get(t,k){return k in t?t[k]:library[k];},
        set(t,k,v){if(k in t)t[k]=v;else library[k]=v;return true;}
    });
    Object.defineProperty(library,"recentSearchBusy",{get:()=>busy(library,recentDelay,recentRequest)});
    Object.assign(library,new Function("context","with(context){"+methods.map(m=>m[0]).join("\n")+"\nreturn {"+methods.map(m=>m[1]).join(",")+"};}")(context));
    function query(value){library.recentQuery=value;library.recentSearching=value!==null;library.resetRecentSearch();}
    function tick(){assert.equal(recentDelay.running,true,"latest query must have a scheduled search");recentDelay.running=false;return library.startRecentSearch();}
    function finish(result){recentRequest.running=false;library.finishRecentOperation(result);}
    return {library,recentDelay,recentRequest,search,row,calls,opened,query,tick,finish};
}
function recentChange(object,key,callback) {
    let value=object[key],armed=true;
    Object.defineProperty(object,key,{get:()=>value,set:next=>{
        if(next===value)return;
        value=next;
        if(armed){armed=false;callback(next);}
    }});
}
const searchReply=f=>({ok:true,value:{rows:[f.row]}});
function recentSearch(f){f.query("model");assert.equal(f.tick(),true);}
function recentResolve(f){recentSearch(f);f.finish(searchReply(f));assert.equal(f.library.selectRecent(f.row,f.library.recentGeneration),true);}

test("recent launcher preserves debounce, exact URI and ordinary retry",()=>{
    const f=recentFixture();recentSearch(f);f.finish(searchReply(f));
    assert.equal(f.library.recentLoaded,true);assert.equal(f.library.recentRows[0],f.row);
    assert.equal(f.library.selectRecent(f.row,f.library.recentGeneration),true);
    f.finish({ok:true,value:{uri:"file:///work/other.blend"}});
    assert.equal(f.library.recentFailed,true);assert.deepEqual(f.opened,[]);
    assert.equal(f.library.selectRecent(f.row,f.library.recentGeneration),true);
    f.finish({ok:true,value:{uri:"file:///work/model.blend"}});
    assert.deepEqual(f.opened,["file:///work/model.blend"]);assert.equal(f.library.stateModel.page,"");
});

test("query change during row delivery schedules only the latest search",()=>{
    const f=recentFixture();recentSearch(f);
    recentChange(f.library,"recentRows",()=>f.query("new"));
    f.finish(searchReply(f));assert.equal(f.library.recentRows.length,0);
    assert.equal(f.library.recentLoaded,false);assert.equal(f.library.recentFailed,false);
    assert.equal(f.library.recentMessage,"최근 파일을 찾는 중…");assert.equal(f.tick(),true);
    assert.deepEqual(f.calls.map(c=>c.slice(-2)),[["search","model"],["search","new"]]);
});

test("query change during loaded notification cannot publish obsolete count",()=>{
    const f=recentFixture();recentSearch(f);
    recentChange(f.library,"recentLoaded",()=>f.query("new"));
    f.finish(searchReply(f));assert.equal(f.library.recentLoaded,false);
    assert.equal(f.library.recentMessage,"최근 파일을 찾는 중…");assert.equal(f.tick(),true);
});

test("query change during failure notification cannot publish obsolete error",()=>{
    for(const result of [{ok:false,message:"old error"},{ok:true,value:{rows:[{}]}}]){
        const f=recentFixture();recentSearch(f);
        recentChange(f.library,"recentFailed",()=>f.query("new"));
        f.finish(result);assert.equal(f.library.recentFailed,false);
        assert.equal(f.library.recentMessage,"최근 파일을 찾는 중…");assert.equal(f.tick(),true);
    }
});

test("desktop refusal after navigation does not write an old error",()=>{
    const f=recentFixture();recentResolve(f);
    f.library.openRecentUri=()=>{f.library.stateModel.page="controls";f.library.resetRecentSearch();return false;};
    f.finish({ok:true,value:{uri:"file:///work/model.blend"}});
    assert.equal(f.library.recentFailed,false);assert.equal(f.library.recentMessage,"");
    assert.equal(f.recentDelay.running,false);assert.equal(f.library.stateModel.page,"controls");
});

test("refused start keeps ownership until its error is published",()=>{
    const f=recentFixture();f.query("model");f.recentRequest.accept=false;
    let messageAtRelease;
    let op=null;
    Object.defineProperty(f.library,"recentOperation",{get:()=>op,set:next=>{
        op=next;if(next===null){messageAtRelease=f.library.recentMessage;}
    }});
    assert.equal(f.tick(),false);assert.match(messageAtRelease,/시작하지 못했습니다/);
    f.recentRequest.accept=true;assert.equal(f.library.startRecentSearch(),true);
    f.finish(searchReply(f));assert.equal(f.library.recentFailed,false);
});

test("obsolete startup does not publish progress after ownership notification",()=>{
    const f=recentFixture();recentSearch(f);f.finish(searchReply(f));
    recentChange(f.library,"recentOperation",()=>f.query("new"));
    assert.equal(f.library.selectRecent(f.row,f.library.recentGeneration),false);
    assert.equal(f.library.recentMessage,"최근 파일을 찾는 중…");assert.equal(f.tick(),true);
    assert.deepEqual(f.calls.map(c=>c.slice(-2)),[["search","model"],["search","new"]]);
});

test("synchronous completion holds reservation until bridge start returns",()=>{
    const f=recentFixture();f.query("model");let busyInside;
    f.recentRequest.start=function(args){f.calls.push(args);this.running=true;f.finish(searchReply(f));
        busyInside=f.library.recentSearchBusy;return true;};
    assert.equal(f.tick(),true);assert.equal(busyInside,true);assert.equal(f.library.recentSearchBusy,false);
    assert.equal(f.library.recentLoaded,true);
});

test("nested terminal callback cannot open the same file twice",()=>{
    const f=recentFixture();recentResolve(f);const reply={ok:true,value:{uri:"file:///work/model.blend"}};
    let reentered=false;
    f.library.openRecentUri=uri=>{f.opened.push(uri);if(!reentered){reentered=true;f.library.finishRecentOperation(reply);}return true;};
    f.finish(reply);assert.deepEqual(f.opened,[reply.value.uri]);
});

test("a nested reset keeps the newer query and blocks premature dispatch",()=>{
    const f=recentFixture();let admitted;
    recentChange(f.library,"recentGeneration",()=>{admitted=f.library.startRecentSearch();f.query("new");});
    f.query("model");assert.equal(admitted,false);assert.equal(f.calls.length,0);
    assert.equal(f.library.recentMessage,"최근 파일을 찾는 중…");assert.equal(f.tick(),true);
    assert.deepEqual(f.calls.map(c=>c.slice(-2)),[["search","new"]]);
});

test("stale completion with empty query, IME or page exit cannot schedule work",()=>{
    for(const cancel of [f=>f.query(null),f=>f.query(""),f=>{f.search.inputMethodComposing=true;f.query("new");},
        f=>{f.library.stateModel.page="controls";f.query("new");}]){
        const f=recentFixture();recentSearch(f);cancel(f);f.finish(searchReply(f));
        assert.equal(f.recentDelay.running,false);assert.equal(f.library.recentRows.length,0);
        assert.equal(f.library.recentSearchBusy,false);assert.equal(f.calls.length,1);
    }
});

test("release observer may complete the replacement search without another timer",()=>{
    const f=recentFixture();recentSearch(f);f.query("new");
    recentChange(f.library,"recentOperation",()=>{
        assert.equal(f.library.startRecentSearch(),true);
        f.finish({ok:true,value:{rows:[]}});
    });
    f.finish(searchReply(f));assert.equal(f.library.recentLoaded,true);
    assert.equal(f.library.recentMessage,"최근 파일 · 0개");assert.equal(f.recentDelay.running,false);
    assert.deepEqual(f.calls.map(c=>c.slice(-2)),[["search","model"],["search","new"]]);
});

test("a completion before the helper dispatch cannot consume its reservation",()=>{
    const f=recentFixture();f.query("model");
    recentChange(f.library,"recentOperation",()=>f.library.finishRecentOperation({ok:false,message:"old"}));
    assert.equal(f.tick(),true);assert.equal(f.library.recentSearchBusy,true);
    assert.equal(f.library.recentFailed,false);f.finish(searchReply(f));
    assert.equal(f.library.recentLoaded,true);assert.equal(f.library.recentSearchBusy,false);
});
