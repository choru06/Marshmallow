// SPDX-License-Identifier: MIT
.pragma library

function unit(seed) {
    // Stable integer hash: no random state, frame time or palette dependency.
    var h = Math.imul(seed ^ 0x9e3779b9, 0x85ebca6b);
    h = Math.imul(h ^ (h >>> 13), 0xc2b2ae35);
    return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
}

// Sample each straight edge independently. Corners and text stay clear.
// Normal-size surfaces use a fixed pitch, so growing one edge adds crystals
// instead of re-rolling all the existing crystals. Only very long edges
// adapt their pitch to keep the paint work bounded.
function crystals(width, height, radius, detailed, frost) {
    if (![width,height,radius].every(Number.isFinite) || width < 32 || height < 24)
        return [];
    var r = Math.max(0, Math.min(radius,width/2,height/2));
    var limit = detailed ? 28 : 16;
    var pitch = frost ? 9 : 12;
    var result = [];
    for (var side=0;side<4;side++) {
        var horizontal = side < 2;
        var length = horizontal ? width : height;
        var margin = r + 4;
        var span = length - margin * 2;
        if (span < 6) continue;
        var step = Math.max(pitch,span/limit);
        var count = Math.min(limit,Math.floor(span/step));
        for (var i=0;i<count;i++) {
            var seed = 1 + side*4096 + i*17 + (frost ? 8192*2 : 0);
            var along = margin + step*(i+0.5+(unit(seed)-0.5)*0.48);
            var size = (frost ? 0.55 : 0.75) + unit(seed+1)*(frost ? 0.7 : 0.85);
            var inset = size+0.8+unit(seed+2)*1.8;
            var x = horizontal ? along : side===2 ? inset : width-inset;
            var y = horizontal ? side===0 ? inset : height-inset : along;
            result.push({side:side,index:i,x:x,y:y,size:size,
                angle:(unit(seed+3)-0.5)*Math.PI,
                light:0.45+0.55*unit(seed+4),
                facet:i%3!==0});
        }
    }
    return result;
}

// A crystal is a tiny diamond split into two differently lit planes. Use
// an orthogonal basis so all vertices are within its guaranteed radius.
function vertices(crystal) {
    var s = crystal.size, a = crystal.angle;
    var ux=Math.cos(a)*s, uy=Math.sin(a)*s;
    var vx=-Math.sin(a)*s*0.68, vy=Math.cos(a)*s*0.68;
    return [[crystal.x+ux,crystal.y+uy],[crystal.x+vx,crystal.y+vy],
        [crystal.x-ux,crystal.y-uy],[crystal.x-vx,crystal.y-vy]];
}
