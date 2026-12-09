// SPDX-License-Identifier: MIT
.pragma library
function ipv4(host) {
    return /^(?:0|[1-9]\d{0,2})(?:\.(?:0|[1-9]\d{0,2})){3}$/.test(host)
        && host.split(".").every(part=>Number(part)<=255);
}
function validIp(value, family, allowZone) {
    if (typeof value!=="string" || !value.length || /\s/.test(value) || value.length>64 || ![0,4,6].includes(family)) return false;
    const scoped=value.split("%");
    if(scoped.length>2 || (scoped.length===2 && (!allowZone || !/^[A-Za-z0-9_.-]{1,15}$/.test(scoped[1])))) return false;
    let host=scoped[0];
    if(!host.includes(":")) return family!==6 && scoped.length===1 && ipv4(host);
    if(family===4) return false;
    // IPv4-embedded IPv6 consumes two 16-bit groups, only at the end.
    if(host.includes(".")){
        const end=host.lastIndexOf(":");
        if(!ipv4(host.slice(end+1))) return false;
        host=host.slice(0,end+1)+"0:0";
    }
    if(!/^[0-9a-f:]+$/i.test(host)) return false;
    const sides=host.split("::");
    if(sides.length>2) return false;
    let groups=[];
    for(const side of sides) if(side!=="") groups=groups.concat(side.split(":"));
    return groups.every(group=>/^[0-9a-f]{1,4}$/i.test(group))
        && (sides.length===2?groups.length<8:groups.length===8);
}

// An identical address in a new observation is not the same user intent.
function sameCopy(a,b) {
    return !!a && !!b && a.observation===b.observation && a.payload===b.payload
        && a.payload!=="" && a.allowed===true && b.allowed===true;
}
function connectivityMark(state, resolution) {
    if (resolution===true) {
        if (state==="resolved") return "check";
        if (state==="unresolved") return "cross";
    } else {
        if (state==="full") return "check";
        if (state==="limited" || state==="portal") return "attention";
        if (state==="none") return "cross";
    }
    return "unknown";
}
