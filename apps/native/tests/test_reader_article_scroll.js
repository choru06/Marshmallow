// Run the article-change handler from the actual QML with a Flickable double.
const assert = require("node:assert/strict");
const {test} = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const qml = fs.readFileSync(path.join(__dirname,"../qml/ReaderArticle.qml"),"utf8");
const changed = qml.match(/function onArticleChanged\(\) \{([\s\S]*?)\n                \}/)[1];

function model(origin=0) {
    const state = {panel:{article:{id:"a"}}, articleScroll:{
        displayedArticleId:"a",
        contentItem:{
            originY:origin, contentY:origin+120, flicking:true, calls:[],
            cancelFlick(){this.calls.push("cancel");this.flicking=false;}
        }
    }};
    state.change = article => {
        state.panel.article=article;
        new Function("scope","with(scope){"+changed+"}")(state);
    };
    return state;
}
test("new article retires previous inertia before returning to its actual origin",()=>{
    for (const origin of [-24,0,16,180]) {
        const state=model(origin), flick=state.articleScroll.contentItem;
        state.change({id:"b"});
        assert.equal(state.articleScroll.displayedArticleId,"b");
        assert.deepEqual(flick.calls,["cancel"]);
        assert.equal(flick.flicking,false);
        assert.equal(flick.contentY,origin);
    }
});
test("metadata or body refresh of the same article preserves active reading",()=>{
    const state=model(16), flick=state.articleScroll.contentItem;
    state.change({id:"a",starred:true,body:"updated"});
    assert.equal(flick.contentY,136);
    assert.equal(flick.flicking,true);
    assert.deepEqual(flick.calls,[]);
});
test("clearing selection retires its motion and a subsequent article starts fresh",()=>{
    const state=model(-15), flick=state.articleScroll.contentItem;
    state.change({});
    assert.equal(state.articleScroll.displayedArticleId,"");
    assert.equal(flick.contentY,-15);
    assert.equal(flick.flicking,false);
    state.change({});
    assert.deepEqual(flick.calls,["cancel"]);
    flick.contentY=50;
    state.change({id:"c"});
    assert.equal(flick.contentY,-15);
    assert.deepEqual(flick.calls,["cancel","cancel"]);
});
test("article identity is safe before a viewport has been created",()=>{
    const state=model();
    state.articleScroll.contentItem=null;
    state.change({id:"b"});
    assert.equal(state.articleScroll.displayedArticleId,"b");
});
test("nested selection triggered during cancel cannot publish an older scroll position",()=>{
    const state=model(0), flick=state.articleScroll.contentItem;
    flick.cancelFlick=function(){
        this.calls.push("cancel");
        if(this.calls.length===1){
            this.originY=30;
            state.change({id:"c"});
            this.contentY=130; // newer observer owns this reading position
        }
    };
    state.change({id:"b"});
    assert.equal(state.articleScroll.displayedArticleId,"c");
    assert.equal(flick.contentY,130);
});
