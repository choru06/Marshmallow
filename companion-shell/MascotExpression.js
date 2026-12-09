// SPDX-License-Identifier: MIT
.pragma library

// Search takes precedence over the unread filter. Only a nonempty scope
// with no unread results can convey relief; an empty history is just quiet.
function notificationMood(searching, unreadOnly, muted, scopeCount) {
    if (searching === true) return 'curious';
    if (unreadOnly === true && Number.isFinite(scopeCount) && scopeCount > 0) return 'relieved';
    return muted === true ? 'calm' : 'sleep';
}

// Optical density follows the actual painted height, independently of
// how breathing, contact and landing compose the foam pose.
function compressionDensity(scaleY) {
    return Number.isFinite(scaleY) ? Math.max(0, Math.min(1, (1 - scaleY) / .3)) : 0;
}

// Coordinates remain in the original 76 x 60 artwork. The two new moods
// are static expressions, not additional animation or celebration states.
function expression(mood, blinking) {
    const closed = blinking || mood === 'sleep' || mood === 'relieved';
    const curious = mood === 'curious';
    return {
        leftWidth: closed ? 9 : curious ? 5 : 6,
        rightWidth: closed ? 9 : 6,
        leftHeight: closed ? 2 : curious ? 5 : mood === 'happy' ? 8 : 7,
        rightHeight: closed ? 2 : mood === 'happy' || curious ? 8 : 7,
        mouthWidth: mood === 'happy' ? 12 : mood === 'sleep' ? 4 : mood === 'relieved' ? 10 : curious ? 6 : 7,
        mouthHeight: mood === 'happy' ? 8 : mood === 'sleep' || curious ? 4 : mood === 'relieved' ? 5 : 3
    };
}

// Aerated foam: slight volume loss under compression, recovery in flight.
// The reciprocal width keeps the silhouette from inflating with overshoot.
function bodyPose(cheer, breath, stretch, amplitude, travel, active, contact) {
    function bound(v, lo, hi) { return Number.isFinite(v) ? Math.max(lo, Math.min(hi,v)) : 0; }
    if (!active) return {x:1,y:1,lift:0};
    const c=bound(cheer,-1.2,1.2), b=bound(breath,0,1);
    const s=bound(stretch,0,0.25), a=bound(amplitude,0,0.12);
    // An intentional hold compresses more than an ordinary automatic hop.
    // Contact is a separate signed clock: slight negative rebound is allowed,
    // but no recipe can flatten the character or create a second full jump.
    const t=bound(contact,-0.25,1), depth=Math.min(0.14,s*3.4);
    const y=Math.max(0.7,Math.min(1.35,1+c*s+b*a-t*depth));
    // Compression is the actual painted height, not the signed clock phase.
    // Zero stretch must not narrow the body while it prepares to hop.
    const area=1-0.04*Math.max(0,1-y)/0.3;
    const distance=bound(travel,0,100);
    const recoil=depth>0 ? Math.max(0,-t)*Math.min(4,distance*0.18) : 0;
    return {x:area/y,y:y,lift:Math.max(Math.max(0,c)*Math.min(10,distance*0.6),recoil)};
}


// The existing contact core remains anchored to the ground. A broad,
// low-opacity penumbra and restrained crown sheen share the painted pose.
function contactLight(lift, scaleX, gloss, texture) {
    function bound(v,lo,hi) { return Number.isFinite(v) ? Math.max(lo,Math.min(hi,v)) : lo; }
    const altitude=bound(lift/12,0,1);
    const compression=bound((scaleX-1)/0.12,0,1);
    return {
        width:68*(1+0.08*altitude+0.06*compression),
        opacity:0.55-0.30*altitude,
        haloWidth:74+6*altitude+3*compression,
        haloHeight:8+3*altitude,
        haloOpacity:0.28*bound(texture,0,1)*(1-0.4*altitude),
        crownOpacity:0.34*bound(gloss,0,1)*(1-0.38*compression)
    };
}

function landingPhase(overshoot) {
    return Number.isFinite(overshoot) && overshoot>0 ? -Math.min(0.4,overshoot*0.28) : 0;
}

// Differential foam contour in the original artwork coordinates. Global
// squash preserves projected area; these local offsets communicate yielding
// crown, broadening ground contact and the face carried by the soft matrix.
// No independent time source: interrupted motion uses the painted height.
function foamContour(scaleY) {
    const d = compressionDensity(scaleY);
    return {
        topRadiusFactor: 0.62 - 0.22 * d,
        baseRadius: 14 - 5 * d,
        faceSpread: 2 * d,
        faceDrop: 1.5 * d,
        cheekSpread: 2.5 * d,
        cheekWidth: 11 + 1.5 * d,
        cheekHeight: 6 - d,
        sheenWidth: 27 + 7 * d,
        sheenHeight: 6 - 1.5 * d,
        sheenRotation: -13 + 5 * d
    };
}
