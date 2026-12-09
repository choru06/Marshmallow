// SPDX-License-Identifier: MIT
.pragma library
function validName(name) {
    return typeof name === "string" && /^[a-z0-9_-]{1,32}$/.test(name);
}
function validBounds(b) {
    return Array.isArray(b) && b.length === 4 && Array.from(b).every(n => Number.isInteger(n) && n >= 0 && n <= 10000)
        && b[0] < b[2] && b[1] < b[3];
}
function validRows(rows) {
    if (!Array.isArray(rows) || rows.length > 32) return false;
    const names = new Set();
    for (const row of rows) {
        if (!row || !validName(row.name) || !validBounds(row.bounds) || names.has(row.name)) return false;
        names.add(row.name);
    }
    return true;
}
function point(x,y,width,height) {
    if (![x,y,width,height].every(Number.isFinite) || width <= 0 || height <= 0) return null;
    const unit = (value,length) => Math.max(0,Math.min(10000,Math.round(value / length * 10000)));
    return [unit(x,width),unit(y,height)];
}
function dragBounds(start,end) {
    if (!start || !end) return null;
    const b=[Math.min(start[0],end[0]),Math.min(start[1],end[1]),Math.max(start[0],end[0]),Math.max(start[1],end[1])];
    return validBounds(b) ? b : null;
}
function nextName(rows) {
    for (let i=1;i<=32;i++) if (!rows.some(row=>row.name==="zone"+i)) return "zone"+i;
    return "";
}
function put(rows,index,name,bounds) {
    if (!validRows(rows) || !validName(name) || !validBounds(bounds)
            || !Number.isInteger(index) || index < -1 || index >= rows.length
            || (index===-1 && rows.length>=32)
            || rows.some((row,i)=>i!==index && row.name===name)) return null;
    const next=rows.slice();
    const row={name:name,bounds:bounds.slice()};
    if (index===-1) next.push(row); else next[index]=row;
    return next;
}
function remove(rows,index) {
    if (!validRows(rows) || !Number.isInteger(index) || index<0 || index>=rows.length) return rows;
    return rows.filter((row,i)=>i!==index);
}
function percent(value) {
    const text=String(value).trim();
    if (!/^\d{1,3}(?:\.\d{1,2})?$/.test(text)) return null;
    const [whole,fraction=""]=text.split(".");
    const units=Number(whole)*100+Number(fraction.padEnd(2,"0"));
    return units<=10000 ? units : null;
}

// Fresh copies: editing a preset never modifies the next invocation.
function preset(id) {
    switch(id) {
    case "creative": return [{name:"main",bounds:[0,0,7000,10000]},
        {name:"tools",bounds:[7000,0,10000,5000]}, {name:"reference",bounds:[7000,5000,10000,10000]}];
    case "development": return [{name:"editor",bounds:[0,0,6000,10000]},
        {name:"browser",bounds:[6000,0,10000,6500]}, {name:"terminal",bounds:[6000,6500,10000,10000]}];
    case "everyday": return [{name:"left",bounds:[0,0,5000,10000]}, {name:"right",bounds:[5000,0,10000,10000]}];
    default: return null;
    }
}
function validSlots(slots) {
    const ids=["creative","development","everyday"];
    return Array.isArray(slots)&&slots.length===ids.length&&ids.every((id,i)=>{const s=slots[i]; return s&&s.id===id
        &&(s.revision===null||s.revision==="missing"||typeof s.revision==="string"&&/^[0-9a-f]{64}$/.test(s.revision))
        &&Number.isInteger(s.count)&&s.count>=0&&s.count<=32
        &&((s.revision!==null&&s.revision!=="missing")||s.count===0);});
}

// Field edits are part of the draft even before Apply. Equivalent percentage
// spellings are not changes; malformed text is still unsaved input.
function fieldsChanged(row, name, fields) {
    if (!row || !Array.isArray(fields) || fields.length !== 4) return false;
    return name !== row.name || Array.from(fields).some((value,i) => percent(value) !== row.bounds[i]);
}
function validRevision(revision, rows, allowMissing) {
    return typeof revision === "string" && (/^[0-9a-f]{64}$/.test(revision)
        || (allowMissing === true && revision === "missing" && rows.length === 0));
}
// A response belongs to the slot captured when the command began, not to
// the currently highlighted row. Never change any other slot's revision.
function updateSlot(slots, id, revision, rows) {
    if (!validSlots(slots) || !validRows(rows) || !validRevision(revision,rows,false)) return null;
    const index = slots.findIndex(slot => slot.id === id);
    if (index < 0) return null;
    const next = slots.slice();
    next[index] = {id:id,revision:revision,count:rows.length};
    return next;
}
