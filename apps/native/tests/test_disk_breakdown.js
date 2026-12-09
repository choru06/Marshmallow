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
