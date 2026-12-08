// SPDX-License-Identifier: MIT
.pragma library
function sameIntent(a,b) {
    return !!a && !!b && a.policy===b.policy && a.saved===b.saved && a.target===b.target
        && a.allowed===true && b.allowed===true;
}
function saveOutcome(accepted, observed, target) {
    return accepted === true && observed === target;
}
