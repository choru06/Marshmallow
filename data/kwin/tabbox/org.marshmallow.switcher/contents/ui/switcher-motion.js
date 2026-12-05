// SPDX-License-Identifier: MIT
.pragma library
// KWin owns Alt+Tab, so it cannot load the shell's Config or motion.js. The
// running shell (shell.qml, motionMirrorText) mirrors its resolved "sheet"
// motion, the one NativeSwitcher and every Marshmallow sheet use, into a
// small INI file; `profile` turns that mirror into durations, curves and the
// entry pose. Without a mirror (no shell has run yet) the switcher follows
// KDE's own short duration.

var VERSION = 1;
// The quiet cubic ease-out motion.js uses for fades and non-spatial motion.
var FALLBACK_CURVE = [1 / 3, 1, 2 / 3, 1, 1, 1];
// Same ceilings as MotionStyle.scaledDuration.
var CAPS = {enter: 1600, fade: 400, select: 500, reduced: 120};

function phase(value) {
    return Number.isFinite(value) ? Math.max(0, Math.min(1, value)) : 1;
}
function duration(platform, cap) {
    return Number.isFinite(platform) && platform > 0 ? Math.round(Math.min(platform, cap)) : 0;
}
function number(raw, fallback, low, high) {
    var value = typeof raw === "number" ? raw : typeof raw === "string" && raw.trim() !== "" ? Number(raw) : NaN;
    return Number.isFinite(value) ? Math.max(low, Math.min(high, value)) : fallback;
}
// QSettings returns INI booleans as strings.
function flag(raw, fallback) {
    if (raw === true || raw === "true" || raw === 1 || raw === "1") return true;
    if (raw === false || raw === "false" || raw === 0 || raw === "0") return false;
    return fallback;
}
// A BezierSpline list: (c1, c2, end) triples ending at (1, 1).
function curve(raw, fallback) {
    var list = Array.isArray(raw) ? raw : typeof raw === "string" ? raw.trim().split(/[\s,]+/) : [];
    var points = list.map(Number);
    var valid = points.length >= 6 && points.length % 6 === 0 && points.length <= 600
        && points.every(function(value) { return Number.isFinite(value) && Math.abs(value) <= 4; })
        && points[points.length - 2] === 1 && points[points.length - 1] === 1;
    return valid ? points : fallback.slice();
}

// read(key) returns the stored value or undefined. platform is
// Kirigami.Units.shortDuration: 0 when KDE's animations are turned off,
// which always wins so the OS-wide switch is honoured here too.
function monotoneCurve(raw) {
    var points = curve(raw, FALLBACK_CURVE);
    var previous = [0, 0];
    for (var i = 0; i < points.length; i += 2) {
        if (points[i] < previous[0] || points[i+1] < previous[1]
                || points[i] > 1 || points[i+1] > 1) return FALLBACK_CURVE.slice();
        previous = [points[i], points[i+1]];
    }
    return points;
}

function profile(read, platform) {
    var get = function(key) { try { return read(key); } catch (error) { return undefined; } };
    var platformOn = Number.isFinite(platform) && platform > 0;
    var mirrored = Number(get("version")) === VERSION;
    if (!mirrored) {
        var short = duration(platform, CAPS.fade);
        return {source: "platform", enabled: short > 0, reduced: false, spatial: short > 0, fade: short > 0,
                enter: short, fadeDuration: short, select: short,
                entryScale: short > 0 ? 0.96 : 1, entryX: 0, entryY: short > 0 ? 6 : 0,
                entryOpacity: short > 0 ? 0.72 : 1,
                scaleCurve: FALLBACK_CURVE.slice(), xCurve: FALLBACK_CURVE.slice(), yCurve: FALLBACK_CURVE.slice(),
                fadeCurve: FALLBACK_CURVE.slice(), selectCurve: FALLBACK_CURVE.slice()};
    }
    var enabled = platformOn && flag(get("enabled"), true);
    var reduced = flag(get("reduced"), false);
    var spatial = enabled && !reduced && flag(get("spatial"), false);
    var limit = function(cap) { return reduced ? Math.min(cap, CAPS.reduced) : cap; };
    var time = function(key, cap) { return enabled ? Math.round(number(get(key), 0, 0, limit(cap))) : 0; };
    var enter = spatial ? time("enter", CAPS.enter) : 0;
    var fade = enabled && (reduced || enter > 0) && flag(get("fade"), true);
    var x = spatial ? number(get("entryX"), 0, -96, 96) : 0;
    var y = spatial ? number(get("entryY"), 0, -96, 96) : 0;
    // Old v1 mirrors omitted the horizontal track. Never turn a legacy
    // zoom/fade record into a dry-fade just because that track is absent.
    if (spatial && x === 0 && y === 0) y = 6;
    return {
        source: "marshmallow", enabled: enabled, reduced: reduced, spatial: spatial, fade: fade,
        enter: enter,
        fadeDuration: fade ? time("fadeDuration", CAPS.fade) : 0,
        select: spatial ? time("select", CAPS.select) : 0,
        entryScale: spatial ? number(get("entryScale"), 0.96, 0.7, 0.98) : 1,
        entryX: x,
        entryY: y,
        entryOpacity: fade ? number(get("entryOpacity"), 0, 0, 1) : 1,
        scaleCurve: curve(get("scaleCurve"), FALLBACK_CURVE),
        xCurve: curve(get("xCurve"), FALLBACK_CURVE),
        yCurve: curve(get("yCurve"), FALLBACK_CURVE),
        fadeCurve: monotoneCurve(get("fadeCurve")),
        selectCurve: curve(get("selectCurve"), FALLBACK_CURVE)
    };
}

// Entry pose for a geometry phase (may overshoot) and a fade phase.
function entryScale(profile, progress) {
    return 1 + (profile.entryScale - 1) * (1 - (Number.isFinite(progress) ? progress : 1));
}
function entryShift(profile, progress, room) {
    var travel = Math.max(-room, Math.min(room, profile.entryY));
    return travel * (1 - (Number.isFinite(progress) ? progress : 1));
}
function entryShiftX(profile, progress, room) {
    var travel = Math.max(-room, Math.min(room, profile.entryX || 0));
    return travel * (1 - (Number.isFinite(progress) ? progress : 1));
}
function fadeOpacity(profile, progress) {
    return profile.entryOpacity + (1 - profile.entryOpacity) * phase(progress);
}

function entryOpacity(progress) { return 0.72 + 0.28 * phase(progress); }
function thumbnailScale(progress) { return 0.965 + 0.035 * phase(progress); }
function markerScale(progress) { return 0.65 + 0.35 * phase(progress); }
