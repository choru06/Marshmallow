// SPDX-License-Identifier: MIT
// node tests/benchmark_theme_numeric_shades.js /tmp/theme-old.js
const fs=require('node:fs');
const path=require('node:path');
const assert=require('node:assert/strict');
const {performance}=require('node:perf_hooks');
const base = {paper:'#FAE8EF',card:'#FFF3F6',tint:'#EFD1DD',wallpaper:'#F0DDE8',berry:'#A34F70',ink:'#38232C',secondary:'#6C4251'};
const hard = {colorMode:'custom',customAccent:'#FFFFFF',customTint:'#F5CEDB',highContrast:true,
    material:'glass',opacityPercent:82,surfaceMaterials:{panel:'glass',dock:'honey',widget:'knit',control:'translucent'}};
function load(source) {
    return new Function(source.replace(/^\.pragma library\s*/, '')+'\nreturn {resolvePalette,readable,readableBerry:typeof readableBerry==="function"?readableBerry:null,mix,contrast,staticTextBackgrounds,textBackgroundsWithStatic,materials,recipes,reset:()=>paletteCache.length=0,track:()=>{let n=0;const old=rgb;rgb=x=>{n++;return old(x)};return ()=>n}};')();
}
function fixture(name, api) {
    if(name==='custom-high') return Array.from({length:8},()=>[base,hard,false]);
    if(name==='accent') return Array.from({length:8},(_,i)=>[base,{...hard,colorMode:'accent',customAccent:['#FFFFFF','#FFFF00','#00FFFF','#AABBCC'][i%4],highContrast:false},false]);
    if(name==='ordinary') return Array.from({length:16},()=>[base,{colorMode:'palette',material:'milk'},false]);
    if(name==='recipes') return api.recipes.slice(0,12).map((entry,i)=>[base,entry.settings,i%2===0]);
    throw Error(name);
}
function equal(a,b) {return JSON.stringify(a)===JSON.stringify(b);}
function referenceReadable(api,colour,grounds,dark,min) {
    const target=dark?'#FFFFFF':'#000000';
    for(let step=0;step<=100;step++) {
        const c=api.mix(colour,target,step/100);
        if(grounds.every(g=>api.contrast(c,g)>=(min||4.5)))return c;
    }
    return target;
}
function referenceBerry(api,palette,fixed,accent,dark,min,steps) {
    const p={...palette};
    for(let step=0;step<=steps;step++) {
        p.berry=api.mix(accent,dark?'#FFFFFF':'#000000',step/steps);
        if(api.textBackgroundsWithStatic(p,fixed).every(g=>api.contrast(p.berry,g)>=min))break;
    }
    return p.berry;
}

const old=load(fs.readFileSync(process.argv[2],'utf8'));
const next=load(fs.readFileSync(path.join(__dirname,'../companion-shell/ThemeCatalog.js'),'utf8'));
function quantiles(raw){
    const ordered=raw.slice().sort((a,b)=>a-b);
    return [.5,.95,.99].map(q=>ordered[Math.ceil(q*ordered.length)-1]);
}
const results=[];
for(const name of ['custom-high','accent','ordinary','recipes']){
    const rows=fixture(name,old);
    function run(api){return rows.map(args=>{api.reset();return api.resolvePalette(...args);});}
    const expected=run(old),raw={baseline:[],candidate:[]};
    for(let i=-5;i<101;i++)for(const label of i%2===0?['baseline','candidate']:['candidate','baseline']){
        const api=label==='baseline'?old:next,start=performance.now();
        const value=run(api),elapsed=performance.now()-start;
        assert.deepEqual(value,expected);
        if(i>=0)raw[label].push(elapsed);
    }
    results.push({name,operations:rows.length,raw,summary:Object.fromEntries(Object.entries(raw).map(([key,v])=>[key,quantiles(v)]))});
}
console.log(JSON.stringify({node:process.version,units:'ms per batch',samples:101,results},null,2));
