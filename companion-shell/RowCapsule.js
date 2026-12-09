// SPDX-License-Identifier: MIT
.pragma library

// Reserve a 4px resting inset and 2px dynamic clearance at the normal
// 52x32 size. Compress the rest diameter uniformly on a constrained track.
function geometry(trackWidth, trackHeight, diameter) {
    const w = Number.isFinite(trackWidth) ? Math.max(0, trackWidth) : 0;
    const h = Number.isFinite(trackHeight) ? Math.max(0, trackHeight) : 0;
    const inset = Math.min(4, w/4, h/4);
    const d = Math.min(Number.isFinite(diameter) ? Math.max(0, diameter) : 0,
        Math.max(0, w-2*inset), Math.max(0, h-2*inset));
    return {width:w, height:h, diameter:d, inset:inset, clearance:inset/2};
}

// The painted capsule's area is w*h-(1-pi/4)*h*h, not its bounding box.
function pose(position, trackWidth, diameter, stretch, trackHeight = diameter+8) {
    const g=geometry(trackWidth,trackHeight,diameter);
    const d=g.diameter;
    if (!(d>0)) return {x:g.width/2,width:0,height:0};
    const pos=Number.isFinite(position)?position:(g.width-d)/2;
    const travel=Math.max(0,g.width-d-2*g.inset);
    const phase=travel>0?Math.max(0,Math.min(1,(pos-g.inset)/travel)):0;
    const amount=Math.min(0.22,Number.isFinite(stretch)?Math.max(0,stretch)*4:0)*4*phase*(1-phase);
    const safeX=Math.max(g.clearance,Math.min(g.width-d-g.clearance,pos));
    const center=safeX+d/2;
    const maxWidth=2*Math.min(center-g.clearance,g.width-center-g.clearance);
    const width=Math.max(d,Math.min(d*(1+amount),maxWidth));
    const area=Math.PI*d*d/4;
    const corner=1-Math.PI/4;
    const height=2*area/(width+Math.sqrt(Math.max(0,width*width-4*corner*area)));
    return {x:center-width/2,width:width,height:height};
}
// A dimensionless logical spring is independent of track geometry. Allow
// bounded overshoot for the existing elastic contour; paint itself clamps.
function position(trackWidth, diameter, phase, mirrored, trackHeight = diameter+8) {
    const g=geometry(trackWidth,trackHeight,diameter);
    const p=Number.isFinite(phase)?Math.max(-1,Math.min(2,phase)):0;
    const travel=Math.max(0,g.width-g.diameter-2*g.inset);
    return g.inset+travel*(mirrored?1-p:p);
}
function target(trackWidth, diameter, checked, mirrored, trackHeight = diameter+8) {
    return position(trackWidth,diameter,checked?1:0,mirrored,trackHeight);
}
