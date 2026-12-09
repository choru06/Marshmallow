// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const source = fs.readFileSync(path.join(__dirname, '../companion-shell/motion.js'), 'utf8')
    .replace(/^\.pragma library\s*/, '');
function load() {
    let calls = 0;
    const math = Object.create(Math);
    math.abs = x => { ++calls; return Math.abs(x); };
    const api = new Function('Math', source + '\nreturn {mechanicalCurve, kineticPlan, resolve, samplePlan, samplePlanVelocity, samplePlanAcceleration};')(math);
    return {api, count:()=>calls, reset:()=>{calls=0;}};
}
const args = [0, .7, 1, 1, .65, 1, .5];
test('nonlinear spring cache returns independent arrays and skips reintegration', () => {
    const {api, count, reset} = load();
    const a = api.mechanicalCurve(...args);
    assert.equal(count(),1536);
    const expected = a.slice();
    a[1] = 999;
    reset();
    const b = api.mechanicalCurve(...args);
    assert.equal(count(),0);
    assert.deepEqual(b,expected);
    assert.notEqual(a,b);
    b[3] = 999;
    assert.deepEqual(api.mechanicalCurve(...args),expected);
});
test('changing each effective spring parameter invalidates exact cache', () => {
    const {api,count,reset} = load();
    const original = api.mechanicalCurve(...args);
    for(const [i,value] of [[0,.2],[1,.6],[2,1.4],[3,1.4],[4,.8],[5,1.2],[6,.8]]) {
        const changed = args.slice();
        changed[i] = value;
        reset();
        const result = api.mechanicalCurve(...changed);
        assert.equal(count(),1536);
        assert.notDeepEqual(result,original);
        reset();
        assert.deepEqual(api.mechanicalCurve(...changed),result);
        assert.equal(count(),0);
    }
});
test('eight-entry LRU evicts the least recently used curve', () => {
    const {api,count,reset} = load();
    for(let i=0;i<8;i++) api.mechanicalCurve(i/10,...args.slice(1));
    reset();
    api.mechanicalCurve(0,...args.slice(1));
    assert.equal(count(),0);
    api.mechanicalCurve(.8,...args.slice(1));
    reset();
    api.mechanicalCurve(.1,...args.slice(1));
    assert.equal(count(),1536);
    reset();
    api.mechanicalCurve(0,...args.slice(1));
    assert.equal(count(),0);
});
test('gesture plan preserves independent geometry and finite sampled motion', () => {
    const {api} = load();
    const settings = api.resolve({},'controls');
    settings.gestureSpringModel = 'mechanical';
    settings.gestureNonlinearDamping = .5;
    const a = api.kineticPlan(settings, 20,0,0,240,'release');
    const b = api.kineticPlan(settings, 20,0,0,240,'release');
    assert.notEqual(a.curve,b.curve);
    assert.deepEqual(a,b);
    assert.equal(api.samplePlan(a,240),0);
    for(let t=0;t<=240;t+=5) {
        for(const f of ['samplePlan','samplePlanVelocity','samplePlanAcceleration'])
            assert.ok(Number.isFinite(api[f](a,t)));
    }
});
