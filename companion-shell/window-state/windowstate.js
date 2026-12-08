// SPDX-License-Identifier: MIT
// Loaded by windowstate.py for as long as the shell runs. KWin itself knows whether a
// window is maximized, fullscreen, minimized, on which output, desktop and activity;
// this reports, per output, whether any window the user can see there fills it.
// Window captions and identities never leave KWin.
"use strict";

const service = "org.marshmallow.WindowState";
const path = "/org/marshmallow/WindowState";
const iface = service + ".Report1";
const maximizeFull = 3;
const watched = [];
let timer = null;
let pending = false;
let last = "";

function currentDesktop(output) {
    if (typeof workspace.currentDesktopForScreen === "function" && output)
        return workspace.currentDesktopForScreen(output);
    return workspace.currentDesktop;
}

function onCurrentDesktop(window, output) {
    if (window.onAllDesktops)
        return true;
    const desktop = currentDesktop(output);
    if (!desktop)
        return true;
    return (window.desktops || []).some(item => item === desktop || (item && item.id === desktop.id));
}

function onCurrentActivity(window) {
    const activities = window.activities || [];
    return activities.length === 0 || activities.indexOf(workspace.currentActivity) !== -1;
}

// Application windows only: docks, desktops, notifications, OSDs, popups and every
// layer-shell surface (the shell's own included) are special or never maximized.
function counts(window) {
    return Boolean(window && !window.deleted && window.managed !== false && !window.specialWindow
                   && (window.normalWindow || window.dialog) && !window.minimized && !window.hidden
                   && window.output && onCurrentActivity(window) && onCurrentDesktop(window, window.output));
}

function snapshot() {
    const screens = Object.create(null);
    for (const output of workspace.screens || [])
        screens[String(output.name)] = { maximized: false, fullscreen: false, windows: 0 };
    for (const window of workspace.windowList()) {
        if (!counts(window))
            continue;
        const entry = screens[String(window.output.name)];
        if (!entry)
            continue;
        entry.windows += 1;
        if (window.fullScreen)
            entry.fullscreen = true;
        else if (window.maximizeMode === maximizeFull)
            entry.maximized = true;
    }
    return { screens: screens };
}

function report(force) {
    if (timer)
        timer.stop();
    pending = false;
    const text = JSON.stringify(snapshot());
    if (!force && text === last)
        return;
    last = text;
    callDBus(service, path, iface, "Update", text);
}

// Several signals arrive for one user action (maximize, then geometry, then output).
// Coalesce within a fixed window from the first event. Restarting the timer
// for every signal could indefinitely delay reports during continuous changes.
function schedule() {
    if (pending)
        return;
    if (!timer) {
        timer = new QTimer();
        timer.interval = 40;
        timer.timeout.connect(function () { report(false); });
    }
    pending = true;
    timer.start();
}

function watch(window) {
    if (!window || watched.indexOf(window) !== -1)
        return;
    watched.push(window);
    for (const name of ["maximizedChanged", "fullScreenChanged", "minimizedChanged", "desktopsChanged",
                        "activitiesChanged", "outputChanged", "hiddenChanged", "hiddenByShowDesktopChanged",
                        "windowClassChanged", "closed"]) {
        if (window[name] && typeof window[name].connect === "function")
            window[name].connect(schedule);
    }
}

function forget(window) {
    const index = watched.indexOf(window);
    if (index !== -1)
        watched.splice(index, 1);
    schedule();
}

for (const window of workspace.windowList())
    watch(window);
workspace.windowAdded.connect(function (window) { watch(window); schedule(); });
workspace.windowRemoved.connect(forget);
for (const name of ["currentDesktopChanged", "currentActivityChanged", "screensChanged", "desktopsChanged"]) {
    if (workspace[name] && typeof workspace[name].connect === "function")
        workspace[name].connect(schedule);
}
report(true);
