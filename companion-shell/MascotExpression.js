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
