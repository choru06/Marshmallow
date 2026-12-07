.pragma library

var minimumLoop = 500;
var maxDelay = 10000;

function validPosition(value, duration) {
    return Number.isSafeInteger(value) && Number.isSafeInteger(duration)
        && duration > 0 && value >= 0 && value <= duration;
}

function validLoop(start, end, duration) {
    return validPosition(start, duration) && validPosition(end, duration)
        && end - start >= minimumLoop;
}

function outside(position, start, end, duration) {
    return validLoop(start, end, duration) && validPosition(position, duration)
        && (position < start || position >= end);
}

function changeDelay(delay, delta) {
    if (!Number.isSafeInteger(delay) || !Number.isSafeInteger(delta)) return 0;
    return Math.max(-maxDelay, Math.min(maxDelay, delay + delta));
}

function subtitlePosition(position, delay) {
    if (!Number.isSafeInteger(position) || position < 0 || !Number.isSafeInteger(delay)
            || Math.abs(delay) > maxDelay) return -1;
    return position - delay;
}
