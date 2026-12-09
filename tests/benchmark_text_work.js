// SPDX-License-Identifier: MIT
// node tests/benchmark_text_work.js /tmp/text-baseline.js
const assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path");
const {sortBench,previewBench}=require("./text_work_fixture");
function load(source){return new Function(source.replace(/^\.pragma library\s*/m,"")+"\nreturn {naturalLineSort,previewText};")();}
const a=load(fs.readFileSync(process.argv[2],"utf8")),b=load(fs.readFileSync(path.join(__dirname,"../companion-shell/TextTools.js"),"utf8"));
for(const [method,groups] of [["naturalLineSort",sortBench()],["previewText",previewBench()]]){
    for(const [name,input,reps] of groups){
        assert.deepEqual(a[method](input),b[method](input));
        function run(api){
            let sum=0,t=Date.now();
            for(let j=0;j<reps;j++){
                const v=api[method](input);sum+=v.length;
                if(method==="naturalLineSort")sum+=v[0].length+v[v.length-1].length;
            }
            return {ms:Date.now()-t,sum};
        }
        run(a);run(b);const pairs=[];
        for(let k=0;k<5;k++){let x,y;if(k%2){y=run(b);x=run(a);}else{x=run(a);y=run(b);}
            assert.equal(x.sum,y.sum);pairs.push([x.ms,y.ms]);}
        console.log(JSON.stringify({method,name,n:input.length,reps,pairs}));
    }
}
