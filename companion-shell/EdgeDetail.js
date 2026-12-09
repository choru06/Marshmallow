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
