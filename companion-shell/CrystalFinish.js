// SPDX-License-Identifier: MIT
.pragma library

var multiply = Math.imul;

function unit(seed) {
    // Stable integer hash: no random state, frame time or palette dependency.
    var h = multiply(seed ^ 0x9e3779b9, 0x85ebca6b);
    h = multiply(h ^ (h >>> 13), 0xc2b2ae35);
    return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
}

// Sample each straight edge independently. Corners and text stay clear.
// Normal-size surfaces use a fixed pitch, so growing one edge adds crystals
// instead of re-rolling all the existing crystals. Only very long edges
// adapt their pitch to keep the paint work bounded.
function crystals(width, height, radius, detailed, frost) {
    return buildCrystals(width,height,radius,detailed,frost,false);
}

function buildCrystals(width, height, radius, detailed, frost, paint) {
    if (!Number.isFinite(width) || !Number.isFinite(height) || !Number.isFinite(radius) || width < 32 || height < 24)
        return [];
    var r = Math.max(0, Math.min(radius,width/2,height/2));
    var limit = detailed ? 28 : 16;
    var pitch = frost ? 9 : 12;
    var result = [];
    var min = Math.min, max = Math.max, floor = Math.floor;
    var cosineOf = Math.cos, sineOf = Math.sin, pi = Math.PI;
    var hash = unit;
    for (var side=0;side<4;side++) {
        var horizontal = side < 2;
        var length = horizontal ? width : height;
        var margin = r + 4;
        var span = length - margin * 2;
        if (span < 6) continue;
        var step = max(pitch,span/limit);
        var count = min(limit,floor(span/step));
        for (var i=0;i<count;i++) {
            var seed = 1 + side*4096 + i*17 + (frost ? 8192*2 : 0);
            var along = margin + step*(i+0.5+(hash(seed)-0.5)*0.48);
            var size = (frost ? 0.55 : 0.75) + hash(seed+1)*(frost ? 0.7 : 0.85);
            var inset = size+0.8+hash(seed+2)*1.8;
            var x = horizontal ? along : side===2 ? inset : width-inset;
            var y = horizontal ? side===0 ? inset : height-inset : along;
            var angle = (hash(seed+3)-0.5)*pi;
            var light = 0.45+0.55*hash(seed+4);
            var facet = i%3!==0;
            if (!paint) {
                result.push({side:side,index:i,x:x,y:y,size:size,angle:angle,light:light,facet:facet});
            } else if (facet) {
                var cosine = cosineOf(angle), sine = sineOf(angle);
                var ux=cosine*size, uy=sine*size;
                var vx=-sine*size*0.68, vy=cosine*size*0.68;
                result.push(x,y,size,light,1,x+ux,y+uy,x+vx,y+vy,x-ux,y-uy,x-vx,y-vy);
            } else {
                result.push(x,y,size,light,0,0,0,0,0,0,0,0,0);
            }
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

// Flat immutable paint geometry: x, y, size, light, facet (0/1), followed
// by four x/y vertex pairs (zero for round crystals). No per-crystal or
// vertex arrays on the paint path. All values use the original arithmetic.
// At most 32 plans * 112 crystals * 13 numeric slots in this engine.
var paintPlanStride = 13;
var paintPlans = new Map();
var paintPlanLimit = 32;
function paintPlan(width, height, radius, detailed, frost) {
    if (!Number.isFinite(width) || !Number.isFinite(height) || !Number.isFinite(radius) || width < 32 || height < 24)
        return [];
    var r = Math.max(0, Math.min(radius,width/2,height/2));
    var key = width + "|" + height + "|" + r + "|" + !!detailed + "|" + !!frost;
    if (paintPlans.has(key)) {
        var cached = paintPlans.get(key);
        paintPlans.delete(key);
        paintPlans.set(key,cached);
        return cached;
    }
    var result = Object.freeze(buildCrystals(width,height,r,detailed,frost,true));
    if (paintPlans.size >= paintPlanLimit) paintPlans.delete(paintPlans.keys().next().value);
    paintPlans.set(key,result);
    return result;
}
