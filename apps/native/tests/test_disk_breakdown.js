// node apps/native/tests/test_disk_breakdown.js
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const qml=fs.readFileSync(path.join(__dirname,'../qml/DiskBreakdown.qml'),'utf8');
const src=qml.slice(qml.indexOf('    function arcPlan'),qml.indexOf('    function resetArcs'));
const {arcPlan,segmentAt,nextSegment}=new Function(src+';return {arcPlan,segmentAt,nextSegment}')();
for(const total of [0,1,3,10,20,100]) for(const values of [[0,1,2],[1,0,1],[5,10,5],[0,0,0],[20,1,3],[1,1,1],[NaN,-1,2]]) {
    const arcs=arcPlan(values.map(v=>({logical:v})),'logical',total);
    for(let j=0;j<720;j++) {
        const fraction=(j+.25)/720, angle=fraction*2*Math.PI-Math.PI/2;
        let sum=0,expected=-1;
        if(total>0) for(let i=0;i<values.length;i++) {
            const v=values[i]; if(!Number.isFinite(v)||v<=0) continue;
            sum+=v/total; if(fraction<sum){expected=i;break;}
        }
        assert.equal(segmentAt(arcs,52+42*Math.cos(angle),52+42*Math.sin(angle),104,104),expected);
    }
    for(let i=0;i<arcs.length;i++) {
        assert.equal(nextSegment(arcs,arcs[i].index,'home'),arcs[0].index);
        assert.equal(nextSegment(arcs,arcs[i].index,'end'),arcs.at(-1).index);
        assert.equal(nextSegment(arcs,arcs[i].index,'previous'),arcs[Math.max(0,i-1)].index);
        assert.equal(nextSegment(arcs,arcs[i].index,'next'),arcs[Math.min(arcs.length-1,i+1)].index);
    }
    assert.equal(segmentAt(arcs,52,52,104,104),-1);
}

const {labelPlan}=new Function(src+';return {labelPlan}')();
function luminance(color) {
    const linear=[1,3,5].map(i=>parseInt(color.slice(i,i+2),16)/255)
        .map(s=>s<=.04045?s/12.92:((s+.055)/1.055)**2.4);
    return .2126*linear[0]+.7152*linear[1]+.0722*linear[2];
}
function contrast(a,b) {
    const x=luminance(a),y=luminance(b);
    return (Math.max(x,y)+.05)/(Math.min(x,y)+.05);
}
function actualArc(theme,index,rounding=0) {
    const color=[theme.accent,theme.ink,theme.muted,theme.tint][index%4];
    const opacity=index>=4?.65:1;
    return '#'+[1,3,5].map(i=>Math.min(255,Math.max(0,Math.round(
        parseInt(color.slice(i,i+2),16)*opacity+parseInt(theme.tint.slice(i,i+2),16)*(1-opacity)
    )+rounding)).toString(16).padStart(2,'0')).join('');
}
for(const filename of ['palettes.json','dark-palettes.json']) {
    const palettes=JSON.parse(fs.readFileSync(path.join(__dirname,'../../../source',filename),'utf8'));
    for(const p of Object.values(palettes)) {
        const theme={...p,onAccent:contrast('#ffffff',p.accent)>contrast('#000000',p.accent)?'#ffffff':'#000000'};
        for(let i=0;i<8;i++) {
            const plan=labelPlan(theme,i);
            for(const rounding of [-1,0,1])
                assert.ok(contrast(plan.ink,plan.backing||actualArc(theme,i,rounding))>=4.5,
                    filename+' '+p.ko+' '+i);
        }
    }
}
// A high-contrast native palette always supplies a legible window/ink pair.
// Exercise every 8-bit gray arc, including translucent arcs with mid-tones
// where neither black nor white can reach 7:1 without an opaque backing.
for(const dark of [false,true]) for(let shade=0;shade<256;shade++) {
    const gray='#'+shade.toString(16).padStart(2,'0').repeat(3);
    const theme={window:dark?'#000000':'#ffffff',ink:dark?'#ffffff':'#000000',
        accent:gray,muted:gray,tint:gray,onAccent:shade<128?'#ffffff':'#000000',highContrast:true};
    for(let i=0;i<8;i++) {
        const plan=labelPlan(theme,i);
        for(const rounding of [-1,0,1])
            assert.ok(contrast(plan.ink,plan.backing||actualArc(theme,i,rounding))>=7,
                'high contrast '+dark+' '+shade+' '+i);
    }
}
assert.ok(qml.includes('const label = panel.labelPlans[i]'));
assert.ok(qml.includes('ctx.fillStyle = label.ink'));
