// SPDX-License-Identifier: MIT
// node tests/benchmark_palette_semantic_cache.js /path/to/baseline
const assert=require("node:assert/strict");
const path=require("node:path");
const {performance}=require("node:perf_hooks");
const load=require("./qml_js_loader");
const baseline=load(path.resolve(process.argv[2],"companion-shell/ThemeCatalog.js"));
const candidate=load("ThemeCatalog.js");
const base={paper:"#FAE8EF",card:"#FFF3F6",tint:"#EFD1DD",wallpaper:"#F0DDE8",berry:"#A34F70",ink:"#38232C",secondary:"#6C4251"};
const roles=["glass","jelly","pearl","porcelain"];
const permutations=[];
for(const a of roles)for(const b of roles.filter(x=>x!==a))for(const c of roles.filter(x=>x!==a&&x!==b)){
    const d=roles.find(x=>x!==a&&x!==b&&x!==c);
    permutations.push({panel:a,dock:b,widget:c,control:d});
}
const fixture={colorMode:"palette",material:"milk",highContrast:true,opacityPercent:82,pressColorMode:"auto",surfaceMaterials:permutations[0]};
const variants=Array.from({length:240},(_,i)=>({...fixture,surfaceMaterials:permutations[i%24],
    customAccent:"#"+i.toString(16).padStart(6,"0"),customTint:i%2?"#000000":"#FFFFFF",
    customPressColor:i%2?"#FF0000":"#0000FF"}));
const stable=Array.from({length:240},()=>fixture);
function run(api,rows){api.paletteCache.length=0;const start=performance.now(),out=rows.map(v=>api.resolvePalette(base,v,false));
    return {elapsed:performance.now()-start,unique:new Set(out).size,out};}
function quantiles(raw){const a=raw.slice().sort((x,y)=>x-y);return Object.fromEntries([50,95,99].map(p=>["p"+p,a[Math.ceil(a.length*p/100)-1]]));}
const results={};
for(const [name,rows] of Object.entries({stable,variants})){
    const expected=JSON.parse(JSON.stringify(run(baseline,rows).out));
    const raw={baseline:[],candidate:[]};const counts={};
    for(let i=-5;i<50;i++)for(const [label,api] of (i%2===0?[["baseline",baseline],["candidate",candidate]]:[["candidate",candidate],["baseline",baseline]])){
        const r=run(api,rows);assert.deepEqual(JSON.parse(JSON.stringify(r.out)),expected);
        if(i>=0)raw[label].push(r.elapsed);counts[label]=r.unique;
    }
    results[name]={samples:50,operations:rows.length,distinctResultObjects:counts,summary:Object.fromEntries(Object.entries(raw).map(([k,v])=>[k,quantiles(v)])),raw};
}
console.log(JSON.stringify({runtime:process.version,units:"ms per batch",results},null,2));
