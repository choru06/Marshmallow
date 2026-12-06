// SPDX-License-Identifier: MIT
.pragma library

var profiles = ["power-saver", "balanced", "performance"];
function eligible(input) {
    const b = input && input.battery;
    return !!input && input.enabled === true && input.active === true && input.control === true
        && Number.isInteger(input.epoch) && input.epoch > 0
        && !!b && b.present === true && typeof b.plugged === "boolean"
        && Number.isInteger(b.percent) && b.percent >= 0 && b.percent <= 100
        && Array.isArray(input.profiles) && input.profiles.length > 0
        && input.profiles.every(p => profiles.includes(p)) && input.profiles.includes(input.profile);
}
function step(previous, input) {
    if (!eligible(input)) return {baseline:null, target:"", skipped:false};
    const baseline = {epoch:input.epoch, plugged:input.battery.plugged};
    if (!previous || previous.epoch !== baseline.epoch || previous.plugged === baseline.plugged)
        return {baseline:baseline, target:"", skipped:false};
    const target = baseline.plugged ? "balanced" : "power-saver";
    if (target === input.profile) return {baseline:baseline, target:"", skipped:false};
    if (input.busy !== false || !input.profiles.includes(target))
        return {baseline:baseline, target:"", skipped:true};
    return {baseline:baseline, target:target, skipped:false};
}
