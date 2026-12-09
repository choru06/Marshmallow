// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const G = require("./qml_js_loader")("HabitProgress.js");

test("fraction is bounded for unknown, invalid and saturated readings", () => {
    for (const count of [undefined,null,NaN,Infinity,-Infinity,-1,0,1,2,8,99,"2"])
        for (const goal of [undefined,null,NaN,Infinity,-1,0,1,2,8,99,"8"]) {
            const p=G.fraction(count,goal);
            assert.ok(Number.isFinite(p) && p>=0 && p<=1);
            if (!Number.isFinite(count) || !Number.isFinite(goal) || goal<=0) assert.equal(p,0);
            else assert.equal(p,Math.max(0,Math.min(1,count/goal)));
        }
});

test("the pending interval is bounded, reversible, and mirrored without changing direction", () => {
    for (const width of [NaN,Infinity,-10,0,1,8,14,48,320,1024])
        for (const saved of [NaN,-1,0,.1,.25,.5,.9,1,2])
            for (const proposed of [NaN,-1,0,.1,.25,.5,.9,1,2]) {
                const a=G.span(width,saved,proposed,false);
                const b=G.span(width,saved,proposed,true);
                const w=Number.isFinite(width)?Math.max(0,width):0;
                const from=G.fraction(saved,1), to=G.fraction(proposed,1);
                assert.equal(a.direction,Math.sign(to-from));
                assert.equal(a.direction,b.direction);
                assert.equal(a.width,b.width);
                assert.ok(a.x>=0 && a.x+a.width<=w+1e-9);
                assert.ok(b.x>=0 && b.x+b.width<=w+1e-9);
                assert.ok(Math.abs(a.x+b.x+a.width-w)<1e-9);
                assert.equal(a.markVisible,a.width>=14);
                assert.equal(a.markVisible,b.markVisible);
                const reverse=G.span(width,proposed,saved,false);
                assert.equal(reverse.direction || 0,-a.direction || 0);
                assert.equal(reverse.width,a.width);
                assert.equal(reverse.x,a.x);
            }
});

test("count layout reserves elastic room and retains full touch targets",()=>{
    for (let width=0;width<=400;width++) for (let number=0;number<=200;number+=5) {
        const columns=G.countColumns(width,number);
        assert.equal(columns,width<104?1:width>=Math.ceil(number*1.12)+112?3:2);
        if(columns===3) assert.ok(width-112>=number*1.12);
        if(columns===2) assert.ok(width>=104);
    }
    for (const scale of [-10,0,1,1.06,1.12,1.2,100,NaN,Infinity]) {
        assert.ok(G.popScale(scale)>=1 && G.popScale(scale)<=1.12);
    }
});

test("queued goal changes do not repaint the committed fraction as saved",()=>{
    const cases=[
        [4,8,4,4,.5,1, true,false,1],
        [4,4,4,8,1,.5, true,false,-1],
        [4,8,6,16,.5,.375, true,true,-1],
        [4,8,2,4,.5,.5, true,true,0],
        [4,8,5,8,.5,.625, false,true,1],
        [4,8,4,8,.5,.5, false,false,0]
    ];
    for(const [saved,goal,count,draftGoal,confirmed,proposed,goalChanged,countChanged,direction] of cases){
        const p=G.reading(saved,goal,count,draftGoal);
        assert.equal(p.confirmed,confirmed);
        assert.equal(p.proposed,proposed);
        assert.equal(p.goalChanged,goalChanged);
        assert.equal(p.countChanged,countChanged);
        assert.equal(p.pending,goalChanged||countChanged);
        assert.equal(G.span(100,p.confirmed,p.proposed,false).direction,direction);
        assert.equal(p.mark,goalChanged?"goal":countChanged?"count":"none");
    }
});
