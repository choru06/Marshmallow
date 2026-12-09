// SPDX-License-Identifier: MIT
// git show 16a4d8c568bd56edc8df0052e80f53591b2b710f:companion-shell/TextTools.js >/tmp/text-old.js
// node tests/benchmark_text_cursor.js /tmp/text-old.js
const assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path");
const {load}=require("./text_cursor_fixture");
const a=load(fs.readFileSync(process.argv[2],"utf8")),b=load(fs.readFileSync(path.join(__dirname,"../companion-shell/TextTools.js"),"utf8"));
const cases=[["simple","한글 ASCII 123\r\n".repeat(3000)],["mixed","한글 👩🏻‍💻 café 한 ".repeat(3000)],
    ["multilingual","漢字 ภาษาไทย हिंदी 👩🏻‍💻 한 é ".repeat(3000)],["emoji","👩‍👩‍👦‍👦 🇰🇷👩🏻‍💻".repeat(3000)],
    ["bytes","한글 👩🏻‍💻 café 한 ".repeat(5000)]];
for(const [kind,input] of cases){
    const calls=kind==="bytes"?300:45;
    function run(api){let sum=0,t=Date.now();for(let k=0;k<calls;k++){
        if(kind==="bytes")sum+=api.utf8Bytes(input);
        else{const r=api.scan(input);sum+=r.characters+r.nonSpace+r.bytes+r.words+r.lines;}
    }return {ms:Date.now()-t,sum};}
    run(a);run(b);const pairs=[];
    for(let i=0;i<5;i++){let x,y;if(i%2){y=run(b);x=run(a);}else{x=run(a);y=run(b);}
        assert.equal(x.sum,y.sum);pairs.push([x.ms,y.ms]);}
    console.log(JSON.stringify({kind,utf16:input.length,calls,pairs}));
}
