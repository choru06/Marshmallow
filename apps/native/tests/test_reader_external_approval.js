// Execute the production approval functions; only the host and dialogs are doubles.
const assert = require('node:assert/strict');
const {test} = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const qml = fs.readFileSync(path.join(__dirname,'../qml/Reader.qml'),'utf8').replace(/\r\n/g, '\n');
function model(){
    const a={id:'a',title:'A'}, b={id:'b',title:'B'};
    const s={feeds:[a,b],feed:'',queryPending:false,pageError:false,readerDialogVisible:false,
        pendingArticle:'',pendingLink:'',selectedId:'article',article:{id:'article',link:'https://example.org/a'},
        calls:[],refreshAllDialog:{approvedIds:[],approvedNames:[],open(){s.calls.push(['refreshDialog']);}},
        originalDialog:{open(){s.calls.push(['originalDialog']);}},
        host:{readerBusy:false,readerAvailable:true,
            refreshReader:id=>{s.calls.push(['single',id]);return true;},
            refreshAllReader:ids=>{s.calls.push(['all',ids]);return true;},
            openReaderOriginal:(id,link)=>{s.calls.push(['open',id,link]);return true;}}};
    const functions=['feedApprovalKey','requestRefresh','refreshApprovalCurrent','confirmRefreshAll','clearOriginalApproval','requestOriginal','originalApprovalCurrent','confirmOriginal'];
    for(const name of functions){
        const match=qml.match(new RegExp('    function '+name+'\\([^\\n]*\\) \\{[\\s\\S]*?\\n    \\}'));
        if(match)s[name]=new Function('s','with(s){return ('+match[0]+');}')(s);
    }
    // Original version opens the dialog without capturing any list.
    if(!s.confirmRefreshAll)s.confirmRefreshAll=()=>s.host.refreshAllReader();
    if(!s.requestOriginal)s.requestOriginal=()=>{s.pendingArticle=s.selectedId;s.pendingLink=s.article.link;s.originalDialog.open();};
    if(!s.confirmOriginal)s.confirmOriginal=()=>!s.pageError&&s.host.openReaderOriginal(s.pendingArticle,s.pendingLink);
    return s;
}
test('same approved identities may be reordered or renamed but only execute once',()=>{
    const s=model();
    s.requestRefresh();
    s.feeds=[{id:'b',title:'New B'},{id:'a',title:'New A'}];
    assert.equal(s.confirmRefreshAll(),true);
    assert.equal(s.confirmRefreshAll(),false);
    assert.deepEqual(s.calls,[['refreshDialog'],['all',['a','b']]]);
});
test('same-count replacement or addition revokes all-feed approval',()=>{
    for(const next of [[{id:'a'},{id:'c'}],[{id:'a'},{id:'b'},{id:'c'}],[{id:'a'}]]){
        const s=model();s.requestRefresh();s.feeds=next;
        assert.equal(s.confirmRefreshAll(),false);
        assert.deepEqual(s.calls,[['refreshDialog']]);
    }
});
test('busy, empty, changed selection, and unavailable states cannot dispatch old approvals',()=>{
    for(const alter of [s=>{s.host.readerBusy=true;},s=>{s.feed='a';},s=>{s.host.readerAvailable=false;}]){
        const s=model();s.requestRefresh();alter(s);
        assert.equal(s.confirmRefreshAll(),false);
        assert.deepEqual(s.calls,[['refreshDialog']]);
    }
    const s=model();s.feeds=[];s.requestRefresh();assert.deepEqual(s.calls,[]);
    s.feeds=[{id:'a'}];s.feed='a';assert.equal(s.requestRefresh(),true);
    assert.deepEqual(s.calls,[['single','a']]);
});
test('original-link approval belongs to exact selected article and URL and is consumed',()=>{
    const s=model();s.requestOriginal();
    assert.equal(s.confirmOriginal(),true);
    assert.equal(s.confirmOriginal(),false);
    assert.deepEqual(s.calls,[['originalDialog'],['open','article','https://example.org/a']]);
});
test('article changes, link edits, query changes and read errors revoke original approval',()=>{
    for(const alter of [s=>{s.selectedId='other';s.article={id:'other',link:s.article.link};},
        s=>{s.article.link='https://example.org/changed';},s=>{s.queryPending=true;},s=>{s.pageError=true;}]){
        const s=model();s.requestOriginal();alter(s);
        assert.equal(s.confirmOriginal(),false);
        assert.deepEqual(s.calls,[['originalDialog']]);
    }
});
test('full URL is in the shared scrollable plain-text message, not an elided custom label',()=>{
    const block=qml.slice(qml.indexOf('    ReaderMessageDialog {\n        id: originalDialog'),
        qml.indexOf('    ColumnLayout {\n        anchors.fill: parent'));
    assert.ok(block.includes('id: originalDialog'));
    assert.ok(block.includes('message:')&&block.includes('root.pendingLink'));
    assert.ok(!block.includes('maximumLineCount')&&!block.includes('elide:')&&!block.includes('contentItem:'));
});
