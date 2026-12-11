// SPDX-License-Identifier: MIT
.pragma library

// Repeated motifs are distributed across the whole straight edge, even
// when the count is capped on a large display. One plan per edge, no
// per-pixel or per-frame sampling. All values are logical pixels.
function edgePlan(length, margin, pitch, cap, detailed) {
    if (![length, margin, pitch, cap].every(Number.isFinite) ||
            length <= 0 || margin < 0 || pitch <= 0 || cap < 1)
        return {count: 0, start: 0, step: 0};
    var span = length - 2 * margin;
    if (span <= 0) return {count: 0, start: 0, step: 0};
    var spacing = pitch * (detailed ? 1 : 1.6);
    var budget = Math.min(96, Math.floor(cap * (detailed ? 1 : 0.5)));
    var count = Math.min(budget, Math.floor(span / spacing));
    if (count < 1) return {count: 0, start: 0, step: 0};
    var step = span / count;
    return {count: count, start: margin + step / 2, step: step};
}

// Reserve a full motif envelope at both rounded corners. If a straight
// gutter cannot fit even one motif, omit it instead of stacking or clipping.
// A minimum separation keeps translucent marks from darkening each other.
function ornamentPlan(width, radius) {
    if (![width, radius].every(Number.isFinite) || width < 100)
        return {count:0,start:0,step:0};
    const margin=Math.max(18, Math.max(0,radius)+8);
    const span=width-2*margin;
    if (span<0) return {count:0,start:0,step:0};
    const desired=Math.min(9,Math.max(3,Math.floor(width/58)));
    const count=Math.min(desired,1+Math.floor(span/18));
    return {count:count,start:count===1?width/2:margin,step:count===1?0:span/(count-1)};
}

// Allocate a fixed total budget across actual straight edges, with each
// side receiving at most its spatial capacity. Coordinates are in logical
// pixels and include the largest motif extent plus antialiasing allowance.
function perimeterPlan(width,height,radius,pitch,budget,extent,inset) {
    if (![width,height,radius,pitch,budget,extent,inset].every(Number.isFinite)
        || width<=0 || height<=0 || pitch<=0 || budget<1 || extent<=0 || inset<extent)
        return [];
    if (Math.min(width,height)<2*(inset+extent)) return [];
    const r=Math.max(0,Math.min(radius,width/2,height/2));
    const margin=Math.max(r+extent,inset+2*extent);
    const lengths=[width,width,height,height];
    const spans=lengths.map(length=>length-2*margin);
    const capacities=spans.map(span=>span<0?0:1+Math.floor(span/Math.max(pitch,2*extent)));
    const counts=[0,0,0,0];
    const limit=Math.min(96,Math.floor(budget));
    for(let i=0;i<limit;i++){
        // Longest remaining spacing wins; opposite edges remain balanced.
        let best=-1, score=-1;
        for(let side=0;side<4;side++){
            if(counts[side]>=capacities[side]) continue;
            const next=spans[side]/(counts[side]+1);
            if(next>score){best=side;score=next;}
        }
        if(best<0)break;
        counts[best]++;
    }
    const result=[];
    for(let side=0;side<4;side++){
        const count=counts[side];
        for(let i=0;i<count;i++){
            const along=count===1?lengths[side]/2:margin+spans[side]*i/(count-1);
            result.push({side:side,x:side<2?along:side===2?inset:width-inset,
                y:side<2?side===0?inset:height-inset:along});
        }
    }
    return result;
}

// A nested deterministic pore field: existing pores keep their material
// coordinates when density or quality changes, rather than redistributing.
function porePlan(length, radius, band, side, detailed) {
    if (![length,radius,band,side].every(Number.isFinite) || length <= 0
        || radius < 0 || band < 4 || band > 10 || !Number.isInteger(side)
        || side < 0 || side > 3) return [];
    const margin = Math.max(radius + 3, band + 3);
    const plan = edgePlan(length, margin, 9, 18, detailed);
    const span = length - 2 * margin;
    const pores = [];
    for (let i = 0; i < plan.count; ++i) {
        const seed = poreSeed(side, i);
        pores.push({u:seed.u, along:margin + span * seed.u, depth:band * seed.depth,
            width:seed.width, height:seed.height, softness:seed.softness});
    }
    return pores;
}

// Four sides and at most 18 pores per side. Cache only material-space
// coefficients, not dimensions or returned mutable geometry.
var poreSeeds = [];
function poreSeed(side, i) {
    const index = side * 18 + i;
    const cached = poreSeeds[index];
    if (cached !== undefined) return cached;
    // Reversed binary digits give nested midpoint subdivisions.
    let n = i + 1, u = 0, bit = 0.5;
    while (n > 0) { u += (n & 1) * bit; n >>= 1; bit *= 0.5; }
    // Stable side/index seed; never hash the changing dimensions.
    let seed = Math.imul(i + 1 + (side + 1) * 41, 0x9e3779b1) >>> 0;
    seed = Math.imul(seed ^ (seed >>> 16), 0x85ebca6b) >>> 0;
    seed = (seed ^ (seed >>> 13)) >>> 0;
    const size = (seed & 255) / 255;
    const depth = ((seed >>> 8) & 255) / 255;
    const shape = ((seed >>> 16) & 255) / 255;
    const jitter = ((seed >>> 24) & 255) / 255;
    u += (jitter - 0.5) * 0.006;
    const width = 0.72 + 0.9 * size;
    return poreSeeds[index] = {u, depth:0.29 + 0.43 * depth, width,
        height:width * (0.70 + 0.28 * shape), softness:0.75 + 0.25 * shape};
}
