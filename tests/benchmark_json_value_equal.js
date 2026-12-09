// SPDX-License-Identifier: MIT
const assert=require('node:assert/strict');
const {performance}=require('node:perf_hooks');
const vm=require('node:vm');
function old(a,b){if(a===b)return true;if(a===null||b===null||typeof a!=="object"||typeof b!=="object"||Array.isArray(a)!==Array.isArray(b))return false;var keys=Object.keys(a);return keys.length===Object.keys(b).length&&keys.every(function(key){return Object.prototype.hasOwnProperty.call(b,key)&&old(a[key],b[key]);});}
const {sameValue:equal}=require('./qml_js_loader')('ThemeCatalog.js');
const baseline=vm.createContext({});vm.runInContext(old.toString(),baseline);old=baseline.old;
const groups={tiny:[],nested:[],array:[]};
for(let i=0;i<4000;i++){
    const a={mode:'custom',accent:'#fefeef',radius:i%20,enabled:true}, b={...a};
    if(i%4===0)b.radius++;
    groups.tiny.push([a,b]);
    const x={appearance:a,widgets:['clock','weather','media'],options:{language:'ko',enabled:true,opacity:i%100}}, y=JSON.parse(JSON.stringify(x));
    if(i%4===0)y.options.opacity++;
    groups.nested.push([x,y]);
    const aa=Array.from({length:32},(_,j)=>({id:'app-'+j,enabled:j%2===0})),bb=JSON.parse(JSON.stringify(aa));
    if(i%4===0)bb[31].enabled=!bb[31].enabled;
    groups.array.push([aa,bb]);
}
for(const [name,pairs] of Object.entries(groups)){
    for(const [a,b] of pairs)assert.equal(equal(a,b),old(a,b));
    const f=[old,equal], times=[[],[]];
    for(let k=0;k<13;k++)for(const j of k%2?[1,0]:[0,1]){
        let count=0;const t=performance.now();
        for(const [a,b] of pairs)count+=f[j](a,b);
        const d=performance.now()-t;assert.equal(count,3000);if(k>=2)times[j].push(d);
    }
    console.log(name,times.map(a=>a.sort((a,b)=>a-b)[5].toFixed(3)));
}
