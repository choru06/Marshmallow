// SPDX-License-Identifier: MIT
.pragma library

// Search takes precedence over the unread filter. Only a nonempty scope
// with no unread results can convey relief; an empty history is just quiet.
function notificationMood(searching, unreadOnly, muted, scopeCount) {
    if (searching === true) return 'curious';
    if (unreadOnly === true && Number.isFinite(scopeCount) && scopeCount > 0) return 'relieved';
    return muted === true ? 'calm' : 'sleep';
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
function bodyPose(cheer, breath, stretch, amplitude, travel, active) {
    function bound(v, lo, hi) { return Number.isFinite(v) ? Math.max(lo, Math.min(hi,v)) : 0; }
    if (!active) return {x:1,y:1,lift:0};
    const c=bound(cheer,-1.2,1.2), b=bound(breath,0,1);
    const s=bound(stretch,0,0.25), a=bound(amplitude,0,0.12);
    const y=Math.max(0.7,Math.min(1.35,1+c*s+b*a));
    // Compression is the actual painted height, not the signed clock phase.
    // Zero stretch must not narrow the body while it prepares to hop.
    const area=1-0.04*Math.max(0,1-y)/0.3;
    return {x:area/y,y:y,lift:Math.max(0,c)*Math.min(10,bound(travel,0,100)*0.6)};
}

// Optical response follows painted compression, not animation time.
// The dense contact core and broad penumbra share one stationary ground plane.
function foamOptics(lift, scaleX, scaleY) {
    function bound(v, lo, hi, fallback) {
        return Number.isFinite(v) ? Math.max(lo, Math.min(hi, v)) : fallback;
    }
    const altitude = bound(lift / 12, 0, 1, 0);
    const compression = bound(scaleX - 1, 0, .12, 0);
    const density = bound((1 - scaleY) / .3, 0, 1, 0);
    const width = 68 * (1 + .08 * altitude + .5 * compression);
    return {
        width: width,
        opacity: .55 - .30 * altitude,
        penumbraWidth: Math.min(82, width + 6 + 4 * altitude),
        penumbraHeight: 8 + 4 * altitude,
        penumbraOpacity: .24 - .12 * altitude,
        density: density
    };
}
