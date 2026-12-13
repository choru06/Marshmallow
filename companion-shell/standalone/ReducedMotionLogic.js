// SPDX-License-Identifier: MIT
.pragma library

// Which reduced-motion action the Marshmallow compositor should be asked for.
// Pure: no QML and no processes. ReducedMotionSync.qml reads the settings
// and runs the command.

var onAction = "reduced-motion-on";
var offAction = "reduced-motion-off";
// The compositor refuses actions while the session is locked, so a refused
// request is asked again a few times and then left until the next change.
var retryDelaysMs = [2000, 10000, 30000];

// Only the Marshmallow compositor knows these actions.
function supported(standalone, compositor) {
    return standalone === true && compositor === "marshmallow";
}

// "" means there is nothing to ask: another compositor, or the saved settings
// are not read yet and a default must not be sent in their place.
//
// The compositor has one switch for all of its own animations (window open
// and close, viewport, workspace switch, overview), and every one of them
// moves or scales something. So both shell settings count: "움직임 줄이기"
// asks for exactly this, and with "애니메이션" off the shell itself shows no
// animation at all, which a still-animating compositor would contradict.
function wantedAction(isSupported, loaded, animationsEnabled, reducedMotion) {
    if (isSupported !== true || loaded !== true) return "";
    return reducedMotion === true || animationsEnabled === false ? onAction : offAction;
}

// argv for the compositor's own `msg` client; null when it must not be run.
function command(program, action) {
    if (typeof program !== "string" || !program || program.includes("\0")) return null;
    if (action !== onAction && action !== offAction) return null;
    return [program, "msg", "action", action];
}

// The compositor answers an accepted action with its name.
function accepted(result, action) {
    return !!result && typeof result === "object" && result.ok === true && result.message === action;
}

// Milliseconds before attempt number `failures + 1`; 0 means stop asking.
// `delays` is read by index and length only: a list handed over from QML can
// arrive as a sequence, which Array.isArray does not recognize.
function retryDelay(delays, failures) {
    const count = delays !== null && typeof delays === "object" ? delays.length : 0;
    if (!Number.isSafeInteger(count) || !Number.isSafeInteger(failures) || failures < 1 || failures > count) return 0;
    const delay = delays[failures - 1];
    return Number.isSafeInteger(delay) && delay > 0 ? delay : 0;
}
