// SPDX-License-Identifier: MIT
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {test}=require('node:test');
const base = {paper:'#FAE8EF',card:'#FFF3F6',tint:'#EFD1DD',wallpaper:'#F0DDE8',berry:'#A34F70',ink:'#38232C',secondary:'#6C4251'};
const hard = {colorMode:'custom',customAccent:'#FFFFFF',customTint:'#F5CEDB',highContrast:true,
    material:'glass',opacityPercent:82,surfaceMaterials:{panel:'glass',dock:'honey',widget:'knit',control:'translucent'}};
const JsonValueEqual = require('./qml_js_loader.js')('JsonValueEqual.js');
function load(source, parse = parseInt) {
    return new Function('JsonValueEqual', 'parseInt', source.replace(/^\.pragma library\s*/, '').replace(/^\.import\s+[^\r\n]+\r?\n/gm, '')+'\nreturn {rgb,hex,resolvePalette,readable,readableBerry:typeof readableBerry==="function"?readableBerry:null,mix,contrast,staticTextBackgrounds,textBackgroundsWithStatic,materials,recipes,reset:()=>paletteCache.length=0,trackMixes:()=>{let n=0;const old=roundedMixRGB;roundedMixRGB=(...args)=>{n++;return old(...args)};return ()=>n},track:()=>{let n=0;const old=rgb;rgb=x=>{n++;return old(x)};return ()=>n}};')(JsonValueEqual, parse);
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

const source=fs.readFileSync(path.join(__dirname,'../companion-shell/ThemeCatalog.js'),'utf8');
test('numeric shade search preserves the original rounded shade and predicate',()=>{
    const api=load(source);
    let seed=27182;
    const random=()=>((seed=Math.imul(seed,1664525)+1013904223|0)>>>0)/2**32;
    const color=()=>"#"+Math.floor(random()*0x1000000).toString(16).padStart(6,"0");
    for(let i=0;i<1000;i++) {
        const c=i%20===0?null:color(), grounds=Array.from({length:i%12},color);
        const dark=i%2===0,min=[undefined,3,4.5,7,21,0][i%6];
        assert.equal(api.readable(c,grounds,dark,min),referenceReadable(api,c,grounds,dark,min));
        const palette={...base,paper:color(),tint:color()};
        const fixed=api.staticTextBackgrounds(palette,{...hard,material:api.materials[i%14].id});
        const steps=i%2===0?100:255, minimum=i%3===0?7:4.5;
        assert.equal(api.readableBerry(palette,fixed,c,dark,minimum,steps),
            referenceBerry(api,palette,fixed,c,dark,minimum,steps));
    }
});
test('cold palette avoids repeated HEX parsing and keeps shared cache contract',()=>{
    const api=load(source), count=api.track();
    const first=api.resolvePalette(base,hard,false);
    assert.ok(count()<250,'RGB parses: '+count());
    const calls=count();
    assert.equal(api.resolvePalette(base,hard,false),first);
    assert.equal(count(),calls);
    assert.equal(first.berry,referenceBerry(api,first,api.staticTextBackgrounds(first,hard),
        first.berry,false,7,100));
});

test('six-digit RGB uses nibble lookup while preserving validation and byte rounding',()=>{
    let genericParses=0;
    const api=load(source,(...args)=>{genericParses++;return parseInt(...args);});
    const referenceRgb=value=>typeof value==='string' && value.length===7 && /^#[0-9a-f]{6}$/i.test(value)
        ? [1,3,5].map(offset=>parseInt(value.slice(offset,offset+2),16)) : [0,0,0];
    const referenceHex=values=>'#'+values.map(channel=>Math.round(Math.max(0,Math.min(255,channel)))
        .toString(16).padStart(2,'0')).join('').toUpperCase();
    for(let i=0;i<65536;i++){
        const value='#'+((i*257+19)&0xffffff).toString(16).padStart(6,'0');
        const color=i%2?value.toUpperCase():value;
        assert.deepEqual(api.rgb(color),referenceRgb(color));
        const channels=[i%256,(i>>8)%256,i%300-20];
        assert.equal(api.hex(channels),referenceHex(channels));
    }
    for(const value of [null,undefined,0,[],{},'#000','#aB09fF','#AABBGG','#123456\n',' #123456','#00000000'])
        assert.deepEqual(api.rgb(value),referenceRgb(value));
    for(const channel of [NaN,undefined,null,Infinity,-Infinity,-0,-1,0.5,254.5,255.5,'42',true])
        assert.equal(api.hex([channel,channel,channel]),referenceHex([channel,channel,channel]));
    assert.equal(genericParses,0,'validated RGB needs no generic parseInt calls');
});

test('fixed contrast failures skip rejected quantized shades without changing output',()=>{
    const api=load(source), mixes=api.trackMixes();
    assert.equal(api.readable('#FFFFFF',['#FFFFFF'],false,7),'#595959');
    assert.ok(mixes()<=12,'fixed-background shade evaluations: '+mixes());
    const before=mixes();
    const palette={...base,paper:'#FFFFFF',tint:'#FFFFFF'};
    assert.equal(api.readableBerry(palette,['#FFFFFF','#000000'],'#FFFFFF',false,7,255),'#000000');
    assert.ok(mixes()-before<=16,'unreachable fixed contrast must skip to the endpoint');
});
test('jump search preserves exact first shade for mixed grounds, ties and sparse inputs',()=>{
    const api=load(source);
    let seed=9867123;
    const random=()=>((seed=Math.imul(seed,1664525)+1013904223|0)>>>0)/2**32;
    const color=()=>"#"+Math.floor(random()*0x1000000).toString(16).padStart(6,"0");
    for(let i=0;i<4000;i++){
        const c=i%50===0?null:color(), dark=i%2===0;
        const grounds=Array.from({length:i%12},color);
        if(i%17===0 && grounds.length>1) delete grounds[1];
        const p={...base,paper:color(),tint:color()};
        const steps=[100,255,1,2,10,100.5][i%6];
        const edge=api.contrast(api.mix(c,dark?'#FFFFFF':'#000000',(i%100)/100),p.paper);
        const limit=[undefined,3,4.5,7,21,0,1,Infinity,NaN,-1,edge,"7"][i%12];
        assert.equal(api.readable(c,grounds,dark,limit),referenceReadable(api,c,grounds,dark,limit));
        assert.equal(api.readableBerry(p,grounds,c,dark,limit,steps),referenceBerry(api,p,grounds,c,dark,limit,steps));
    }
});
