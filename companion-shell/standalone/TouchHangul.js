// SPDX-License-Identifier: MIT
.pragma library

// Dubeolsik composition for the current character only. Do not keep a
// preedit string or keystroke history outside the receiving field.
const initials = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ";
const vowels = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ";
const finals = " ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ";
const pairs = ["ㅗㅏㅘ","ㅗㅐㅙ","ㅗㅣㅚ","ㅜㅓㅝ","ㅜㅔㅞ","ㅜㅣㅟ","ㅡㅣㅢ",
               "ㄱㅅㄳ","ㄴㅈㄵ","ㄴㅎㄶ","ㄹㄱㄺ","ㄹㅁㄻ","ㄹㅂㄼ","ㄹㅅㄽ",
               "ㄹㅌㄾ","ㄹㅍㄿ","ㄹㅎㅀ","ㅂㅅㅄ"];

function syllable(first, middle, last) {
    return String.fromCharCode(0xac00 + (first * 21 + middle) * 28 + last);
}

// Empty key removes one composition step.
function edit(previous, key) {
    const code = previous.charCodeAt(0) - 0xac00;
    const vowel = key ? vowels.indexOf(key) : -1;
    if (!(code >= 0 && code < 11172)) {
        const initial = initials.indexOf(previous);
        if (!key) return "";
        return previous && initial >= 0 && vowel >= 0
            ? syllable(initial, vowel, 0) : previous + key;
    }
    const first = Math.floor(code / 588);
    const middle = Math.floor(code / 28) % 21;
    const last = code % 28;
    const current = last ? finals[last] : vowels[middle];
    const split = pairs.find(pair => pair[2] === current);
    if (!key) {
        if (last) return syllable(first, middle, split ? finals.indexOf(split[0]) : 0);
        return split ? syllable(first, vowels.indexOf(split[0]), 0) : initials[first];
    }
    if (last && vowel >= 0) {
        const next = split ? split[1] : current;
        return syllable(first, middle, split ? finals.indexOf(split[0]) : 0)
            + syllable(initials.indexOf(next), vowel, 0);
    }
    const joined = pairs.find(pair => pair[0] === current && pair[1] === key);
    if (joined) return last ? syllable(first, middle, finals.indexOf(joined[2]))
                            : syllable(first, vowels.indexOf(joined[2]), 0);
    const finalIndex = finals.indexOf(key);
    if (!last && finalIndex > 0) return syllable(first, middle, finalIndex);
    return previous + key;
}
