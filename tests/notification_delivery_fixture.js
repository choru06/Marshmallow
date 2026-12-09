// SPDX-License-Identifier: MIT
function load(source) {
    return new Function(source.replace(/^\.pragma library\s*/m,"")+
        "\nreturn {sameClearTargets,clearTargets,markRead,markUnread,noteKey};")();
}
function records(api,size) {
    const notes=Array.from({length:size},(_,i)=>({id:i+1,summary:"mail "+i,body:"body",urgency:1}));
    const order=Object.fromEntries(notes.map((r,i)=>[r.id,i+1]));
    const targets=api.clearTargets(notes.map(note=>({key:String(note.id),app:"Mail",note})),"",order);
    return {notes,order,targets};
}
module.exports={load,records};
