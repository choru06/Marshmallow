// Run production row handlers against mutable queue/delegate observations.
const assert = require('node:assert/strict');
const {test} = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../qml/VideoPlayer.qml'), 'utf8');

function fixture(action) {
    const calls = [];
    const root = {
        queue: [{path:'/a.mp4'}, {path:'/b.mp4'}, {path:'/c.mp4'}],
        generation: 3, navigationEpoch: 7,
        playIndex(index) { calls.push(['play',this.queue[index].path]); },
        removeIndex(index) { calls.push(['remove',this.queue[index].path]); }
    };
    const methods = ['queueActionIntent', 'applyQueueAction'].map(name => {
        const start = source.indexOf('    function '+name+'(');
        return start < 0 ? '' : source.slice(start,source.indexOf('\n    }',start)+6);
    }).join('\n');
    if (methods.trim()) Object.assign(root,new Function('root', 'with(root){'+methods+
        ';return {queueActionIntent,applyQueueAction}}')(root));
    const row = {index:1,modelData:root.queue[1]};
    const anchor = action === 'play' ? 'primary: row.index === root.currentIndex' :
        'Accessible.name: qsTr("목록에서 제거: %1").arg(row.modelData.name)';
    const start = source.indexOf(anchor);
    assert.ok(start>=0);
    const fragment = source.slice(start,source.indexOf('\n                        }',start)>=0 ?
        source.indexOf('\n                        }',start):source.length);
    const handlers = {};
    for (const name of ['Pressed','Canceled','Clicked']) {
        const match = fragment.match(new RegExp('on'+name+': (\\{[\\s\\S]*?\\n                            \\}|[^\\n]+)'));
        handlers[name] = match ? match[1] : '';
    }
    assert.ok(handlers.Clicked);
    const api = new Function('root','row', 'let heldQueue; return {'+
        'press(){'+handlers.Pressed+'},cancel(){'+handlers.Canceled+'},click(){'+handlers.Clicked+'}}')(root,row);
    return {root,row,calls,...api};
}

for (const action of ['play','remove']) {
    test(action+' held across delegate retarget cannot act on new row',()=>{
        const f = fixture(action);
        f.press();
        f.root.queue.shift();
        f.root.navigationEpoch++;
        f.row.modelData=f.root.queue[1];
        f.click();
        assert.deepEqual(f.calls,[]);
    });
    test(action+' held across same-path refresh cannot act on new approval',()=>{
        const f=fixture(action);
        f.press();
        f.root.navigationEpoch++;
        f.click();
        assert.deepEqual(f.calls,[]);
    });
    test(action+' held across clip change is rejected',()=>{
        const f=fixture(action);
        f.press();
        f.root.generation++;
        f.click();
        assert.deepEqual(f.calls,[]);
    });
    test(action+' valid gesture and fresh keyboard/accessibility activation work',()=>{
        const f=fixture(action);
        f.press(); f.click();
        f.press(); f.cancel();
        f.root.navigationEpoch++;
        f.row.index=2; f.row.modelData=f.root.queue[2];
        f.click();
        assert.deepEqual(f.calls,[[action,'/b.mp4'],[action,'/c.mp4']]);
    });
    test(action+' stale delegate without held gesture is rejected',()=>{
        const f=fixture(action);
        f.row.modelData={path:'/stale.mp4'};
        f.click();
        assert.deepEqual(f.calls,[]);
    });
}
