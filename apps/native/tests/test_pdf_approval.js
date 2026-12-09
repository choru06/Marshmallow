// node apps/native/tests/test_pdf_approval.js
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const qml=fs.readFileSync(path.join(__dirname,'../qml/Pdf.qml'),'utf8');
const src=qml.slice(qml.indexOf('    function approvedScope'),qml.indexOf('    // Keep the same point'));
const approved=new Function(src+';return approvedScope')();
for(const a of ['', 'image://pdf/page/1/0','image://pdf/page/1/1','image://pdf/page/2/0'])
 for(const b of ['', 'image://pdf/page/1/0','image://pdf/page/1/1','image://pdf/page/2/0'])
  for(const busy of [true,false]) assert.equal(approved(a,b,busy),!busy&&a!==''&&a===b);
