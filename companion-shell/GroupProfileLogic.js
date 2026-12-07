// SPDX-License-Identifier: MIT
.pragma library

function validName(name) {
    return typeof name==="string" && (name==="" || /^[a-z0-9_-]{1,32}$/.test(name));
}
function validBounds(b) {
    return Array.isArray(b) && b.length===4 && b.every(n=>Number.isInteger(n)&&n>=0&&n<=10000)
        && b[0]<b[2] && b[1]<b[3];
}
function validKeys(keys) {
    return Array.isArray(keys)&&keys.length<=16&&keys.every(k=>typeof k==="string"&&k.length>0&&k.length<=128);
}
function validReply(reply) {
    if (!reply||reply.ok!==true||typeof reply.enabled!=="boolean"||!Array.isArray(reply.profiles)
            ||reply.profiles.length>17) return false;
    if (!reply.enabled) return reply.profiles.length===0;
    if (!reply.profiles.length||!reply.profiles[0]||reply.profiles[0].name!=="") return false;
    const names=new Set();
    for (const p of reply.profiles) {
        if (!p||!validName(p.name)||names.has(p.name)||!["saved","missing","invalid"].includes(p.status)
                ||!validKeys(p.save)||!validKeys(p.launch)||!validKeys(p.restore)||!Array.isArray(p.members)) return false;
        names.add(p.name);
        if (p.status!=="saved") {
            if (p.workspace!==0||p.members.length!==0) return false;
            continue;
        }
        if (!Number.isInteger(p.workspace)||p.workspace<1||p.workspace>9||p.members.length<2||p.members.length>32) return false;
        const ids=new Set();
        for (const m of p.members) {
            if (!m||typeof m.appId!=="string"||!m.appId.length||m.appId.length>256||ids.has(m.appId)
                    ||!validBounds(m.bounds)||typeof m.allowed!=="boolean") return false;
            ids.add(m.appId);
        }
    }
    return true;
}
function selectIndex(rows,name) {
    const i=rows.findIndex(p=>p.name===name);
    return i>=0?i:rows.length?0:-1;
}
function displayId(value) {
    // Format controls in client-supplied app IDs must not spoof visual labels.
    return value.replace(/[\u0000-\u001f\u007f-\u009f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/g,"\ufffd");
}
function statusLabel(status) {
    return status==="saved"?"저장됨":status==="missing"?"비어 있음":"파일 확인 필요";
}
