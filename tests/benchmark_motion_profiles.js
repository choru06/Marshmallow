// SPDX-License-Identifier: MIT
// Pure JS recipe work only, not QML construction or first frame timing.
const {performance} = require("node:perf_hooks");
const {resolve, channels} = require("./qml_js_loader.js")("motion.js");
const settings = {motionOverrides: {curve: "timeline", timelineCount: 5,
    timelineTime1: 0.2, timelineTime2: 0.3, timelineXMode: "independent", timelineXTiming: "detached"}};
const consumers = 12000;
function run(get) {
    let sum = 0;
    for (let i = 0; i < consumers; ++i) sum += get(channels[i % channels.length]).travel;
    return sum;
}
resolve(settings, channels[0]);
let start = performance.now();
const repeated = run(channel => resolve(settings, channel));
const repeatedMs = performance.now() - start;
start = performance.now();
const profiles = Object.fromEntries(channels.map(channel => [channel, resolve(settings, channel)]));
const shared = run(channel => profiles[channel]);
const sharedMs = performance.now() - start;
if (repeated !== shared) throw Error("recipe result mismatch");
console.log(JSON.stringify({consumers, channels: channels.length,
    repeatedMs, sharedMs, speedup: repeatedMs / sharedMs}, null, 2));
