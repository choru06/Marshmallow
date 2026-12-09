// Run: node apps/native/tests/test_pdf_viewport.js
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const qml = fs.readFileSync(path.join(__dirname, '../qml/Pdf.qml'), 'utf8').replace(/\r\n/g, '\n');
const start = qml.indexOf('    function pageAxis');
const sizeStart = qml.indexOf('    function pageSize', start);
const end = qml.indexOf('\n    }', sizeStart);
assert.ok(start >= 0 && sizeStart > start && end > sizeStart);
const source = qml.slice(start, end + 6);
const {pageAxis,pageSize} = new Function(source + ';return {pageAxis,pageSize}')();
const close = (a,b) => Math.abs(a-b)<1e-8;
for(const ow of [240,480,900]) for(const nw of [230,480,1000])
    for(const op of [120,240,500,1400]) for(const np of [130,240,700,1800])
        for(const fraction of [0,0.25,0.5,0.75,1]) {
            const x=Math.max(0,op-ow)*fraction;
            const y=pageAxis(op,ow,x,np,nw);
            assert.ok(y>=-1e-8 && y<=Math.max(0,np-nw)+1e-8);
            const anchor=(x+ow/2-(Math.max(op,ow)-op)/2)/op;
            if(np>nw && y>1e-8 && y<np-nw-1e-8)
                assert.ok(close((y+nw/2)/np,anchor));
        }
assert.deepEqual(pageSize(800,500,100,200,2),[500,1000]);
assert.deepEqual(pageSize(400,800,300,100,3),[1200,400]);
assert.deepEqual(pageSize(0,1,2,3,1),[0,0]);
assert.equal(pageAxis(1000,500,125,1250,500),218.75);
