// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path"),test=require("node:test");
const {sortCases,previewCases}=require("./text_work_fixture");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/TextTools.js"),"utf8");
const tools=new Function(source.replace(/^\.pragma library\s*/m,"")+"\nreturn {naturalLineSort,transform,previewText};")();
// Original comparator and preview from 6e0fc25924f6a6250a04f371ccce7c80951d0bc1.
const reference=new Function("function naturalLineSort(lines) {\n    const records = lines.map(line => {\n        const parts = line.normalize(\"NFC\").toLowerCase().split(/([0-9]+)/);\n        const padding = [];\n        for (let i = 1; i < parts.length; i += 2) {\n            const digits = parts[i];\n            parts[i] = digits.replace(/^0+/, \"\") || \"0\";\n            padding.push(digits.length);\n        }\n        return {line, parts, padding};\n    });\n    const compare = (a,b) => a < b ? -1 : a > b ? 1 : 0;\n    records.sort((a,b) => {\n        const size = Math.min(a.parts.length,b.parts.length);\n        for (let i=0;i<size;i++) {\n            const x=a.parts[i], y=b.parts[i];\n            const order=(i%2 ? x.length-y.length : 0) || compare(x,y);\n            if (order) return order;\n        }\n        const length=a.parts.length-b.parts.length;\n        if (length) return length;\n        for (let i=0;i<a.padding.length;i++) {\n            const order=a.padding[i]-b.padding[i];\n            if (order) return order;\n        }\n        return compare(a.line,b.line);\n    });\n    return records.map(record=>record.line);\n}\nfunction previewText(text) {\n    // Bound vertical extent as well as text length, including CRLF and CR.\n    let end = Math.min(text.length, 2000);\n    const breaks = /\\r\\n|\\r|\\n/g;\n    let match, count = 0;\n    while ((match = breaks.exec(text)) !== null && match.index < end) {\n        if (++count === 20) { end = Math.min(end, breaks.lastIndex); break; }\n    }\n    // Do not cut between surrogate code units or in the middle of CRLF.\n    const last = text.charCodeAt(end - 1), next = text.charCodeAt(end);\n    if ((last >= 0xD800 && last <= 0xDBFF && next >= 0xDC00 && next <= 0xDFFF)\n            || (last === 13 && next === 10)) end--;\n    return text.slice(0, end);\n}\n"+"\nreturn {naturalLineSort,previewText};")();
test("duplicate-heavy natural sort prepares only distinct exact strings",()=>{
    const rows=Array.from({length:12000},(_,i)=>["frame2","frame02","Frame2","한글10"][i%4]);
    let calls=0;const normalize=String.prototype.normalize;
    String.prototype.normalize=function(...args){calls++;return normalize.apply(this,args);};
    let result;
    try{result=tools.naturalLineSort(rows);}finally{String.prototype.normalize=normalize;}
    assert.equal(calls,4);
    assert.deepEqual(result,reference.naturalLineSort(rows));
});
test("natural sort retains duplicates, padding, original spelling and exact stable results",()=>{
    let n=0;
    for(const rows of sortCases()){
        assert.deepEqual(tools.naturalLineSort(rows),reference.naturalLineSort(rows));n++;
    }
    assert.equal(n,5000);
    const inputs=["frame2","Frame2","frame02","frame2","é2","e\u03012",""];
    const text=inputs.join("\r\n")+"\r\n";
    assert.equal(tools.transform(text,"sort-natural"),reference.naturalLineSort(inputs).join("\n")+"\n");
    assert.equal(tools.transform("x".repeat(100001),"sort-natural"),null);
});
test("preview regex work never sees more than its 2000-unit prefix and lookahead",()=>{
    let max=0;
    const exec=RegExp.prototype.exec;
    RegExp.prototype.exec=function(input){max=Math.max(max,String(input).length);return exec.call(this,input);};
    let result;
    try{result=tools.previewText("x".repeat(100000)+"\n");}finally{RegExp.prototype.exec=exec;}
    assert.equal(result,"x".repeat(2000));
    assert.ok(max<=2001,"regex scanned "+max+" units");
});
test("preview preserves CRLF, surrogate pairs and 20-break boundary",()=>{
    let n=0;
    for(const value of previewCases()){
        assert.equal(tools.previewText(value),reference.previewText(value));n++;
    }
    assert.equal(n,10000);
    assert.equal(tools.previewText("x".repeat(1999)+"\r\n"),"x".repeat(1999));
    assert.equal(tools.previewText("x".repeat(1999)+"😀"),"x".repeat(1999));
    assert.equal(tools.previewText("a\r\n".repeat(21)),"a\r\n".repeat(20));
});
