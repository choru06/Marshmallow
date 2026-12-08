// SPDX-License-Identifier: MIT
const test=require("node:test");
const assert=require("node:assert/strict");
const p=require("./qml_js_loader.js")("RandomPick.js");
test("invalid or throwing random sources fail closed",()=>{
 for(const value of [null,false,true,"0.5",{},[],NaN,Infinity,-1,1]) assert.equal(p.randomIndex(6,()=>value),-1);
 assert.equal(p.randomIndex(6,()=>{throw Error("source")}),-1);
 assert.equal(p.rollDice("2",6,()=>null).ok,false);
});
test("full width numeric keyboard input preserves strict grouping",()=>{
 for(let i=-9999;i<=9999;i++){
  const wide=String(i).replace(/[0-9-]/g,c=>String.fromCharCode(c.charCodeAt(0)+0xFEE0));
  assert.equal(p.parseInteger(wide),i);
 }
 assert.equal(p.parseInteger("１，２３４"),1234);
 for(const x of ["１，２","①","１ ２","１２．３"]) assert.equal(p.parseInteger(x),null);
});
