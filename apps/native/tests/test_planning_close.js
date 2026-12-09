// node apps/native/tests/test_planning_close.js
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const qml=fs.readFileSync(path.join(__dirname,'../qml/PlanningDiscardDialog.qml'),'utf8');
const src=qml.slice(qml.indexOf('    function closeDecision'),qml.indexOf('    function intercept'));
const decision=new Function(src+';return closeDecision')();
for(const a of [true,false]) for(const b of [true,false]) for(const c of [true,false]) for(const d of [true,false])
 assert.equal(decision(a,b,c,d),a?'close':b||d?'wait':c?'confirm':'close');
