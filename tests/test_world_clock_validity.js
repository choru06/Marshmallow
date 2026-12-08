// SPDX-License-Identifier: MIT
const test=require("node:test");
const assert=require("node:assert/strict");
const c=require("./qml_js_loader.js")("WorldClock.js");
test("invalid clock samples never produce NaN readouts or DST flags",()=>{
 for(const city of c.cities) for(const t of [null,undefined,"0",false,NaN,Infinity,-Infinity,9e15,-9e15]){
  assert.equal(c.offsetAt(city.id,t),null);
  assert.equal(c.localParts(city.id,t),null);
  assert.equal(c.isSummerTime(city.id,t),false);
  assert.equal(c.rows([city.id],city.id,t).length,0);
 }
});
test("valid instants preserve minute fields and numeric offsets",()=>{
 for(const city of c.cities) for(let t=Date.UTC(2026,0,1);t<Date.UTC(2027,0,1);t+=3600000*7){
  const p=c.localParts(city.id,t);
  assert.ok(p.hour>=0&&p.hour<24&&p.minute>=0&&p.minute<60);
  assert.equal(p.offset,c.offsetAt(city.id,t));
 }
});
