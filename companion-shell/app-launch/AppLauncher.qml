// SPDX-License-Identifier: MIT
import QtCore
import QtQuick
import Quickshell
import Quickshell.Io
import "../app-icons" as Artwork

Scope {
    id: launcher
    property bool dark: false
    // A scene keeps its own feedback signals, while ShellRoot owns the queue.
    // Numeric origin IDs never retain a destroyed output or get reused.
    property var sharedLauncher: null
    property int originId: 0
    property int nextOriginId: 0
    onSharedLauncherChanged: originId = 0
    signal routedProfileResult(int origin, string appId, string appName, string kind, string message)
    property var queuedProfiles: []
    property int launchToken: 0
    property bool profileBusy: false
    property var activeProfile: null
    property var drainingProfile: null
    signal launchOutcomeUnknown(string appId, string appName)
    readonly property int profileQueueTimeout: 8000
    readonly property int profileWindowTimeout: 10000
    // A successful helper reply is not a visible window. Keep only the exact
    // desktop ID reserved while its first window is still being observed.
    property var visibleAppIds: []
    property bool exactAppIds: false
    property var awaitingWindows: []
    // Detached Exec has no acknowledgement. A double click is one ordinary
    // launch gesture, not a profile reservation or evidence of a new window.
    property var recentDispatches: []
    onVisibleAppIdsChanged: pruneWindowWaits(Date.now())
    onExactAppIdsChanged: pruneWindowWaits(Date.now())
    signal profileLaunchAccepted(string appId)
    signal launchFailed(string appId, string appName, string message)
    Loader {
        id: profileTransport
        active: !launcher.sharedLauncher
        source: Qt.resolvedUrl("../AppLabTransport.qml")
        onLoaded: launcher.flushProfiles()
    }
    Connections {
        target: profileTransport.item
        function onAvailableChanged() { launcher.transportAvailable(); }
        function onCompleted(token, result) { launcher.completeProfile(token, result); }
    }
    Connections {
        target: launcher.sharedLauncher
        function onRoutedProfileResult(origin, appId, appName, kind, message) {
            launcher.receiveProfileResult(origin, appId, appName, kind, message);
        }
    }
    function registerOrigin() {
        return ++nextOriginId;
    }
    function receiveProfileResult(origin, appId, appName, kind, message) {
        if (originId <= 0 || origin !== originId) return;
        notifyProfileResult(appId, appName, kind, message);
    }
    function notifyProfileResult(appId, appName, kind, message) {
        if (kind === "unknown") launchOutcomeUnknown(appId, appName);
        else if (kind === "failed") launchFailed(appId, appName, message);
        else if (kind === "accepted") profileLaunchAccepted(appId);
    }
    // The caller owns one receipt, not all outcomes for an app or output.
    // Retire it before a callback can re-enter, including during helper drain.
    function settleLaunch(request, kind) {
        // The shared queue owns the gesture across outputs and drawer teardown.
        // Record even a callback-less pin, before a receipt can re-enter.
        if (kind === "dispatched" && request.appId && !hasVisibleProfileWindow(request.appId, exactAppIds)) {
            recentDispatches = recentDispatches.filter(item => item.appId !== request.appId)
                .concat([{appId: request.appId, dispatchedAt: Date.now()}]);
        }
        const callback = request.callback;
        if (typeof callback !== "function") return;
        request.callback = null;
        try { callback(kind); }
        catch (_) { console.warn("Could not deliver app launch result."); }
    }
    function reportProfileResult(request, kind, message) {
        if (request.origin > 0)
            routedProfileResult(request.origin, request.appId, request.appName, kind, message || "");
        else
            notifyProfileResult(request.appId, request.appName, kind, message || "");
        settleLaunch(request, kind);
    }
    function transportAvailable() {
        if (!profileTransport.item || !profileTransport.item.available) return;
        drainingProfile = null;
        Qt.callLater(flushProfiles);
    }
    function completeProfile(token, result) {
        if (token !== launchToken || !activeProfile) return;
        const request = activeProfile;
        // The transport may still be terminating/draining after a timeout.
        // Do not let another click enqueue this same app in that interval.
        if (!result || result.outcomeUnknown === true) {
            drainingProfile = request;
            activeProfile = null;
            profileBusy = false;
            reportProfileResult(request, "unknown", "");
        } else {
            if (result.ok === true && !hasVisibleProfileWindow(request.appId)) {
                awaitingWindows = awaitingWindows.concat([{appId: request.appId, acceptedAt: Date.now()}]);
            }
            activeProfile = null;
            profileBusy = false;
            if (result.ok !== true)
                reportProfileResult(request, "failed",
                    result.message || "앱을 열지 못했습니다. 실험실에서 실행 설정을 확인해 주세요.");
            else
                reportProfileResult(request, "accepted", "");
        }
        flushProfiles();
    }
    function hasVisibleProfileWindow(appId, allowExact) {
        // The monitor may report a normalized ID or startup-class alias.
        // Reuse the existing catalog's identity map, which marks collisions
        // with null, rather than releasing two case-distinct profile IDs.
        const id = String(appId);
        const entries = Artwork.AppIcons.entries || {};
        return visibleAppIds.some(open => {
            const raw = String(open);
            // An exact native snapshot can end a detached gesture even for
            // case-colliding desktop IDs. Profile waits stay conservative.
            if (allowExact === true && raw === id) return true;
            const key = raw.toLowerCase();
            if (Object.prototype.hasOwnProperty.call(entries, key)) {
                const entry = entries[key];
                return !!entry && String(entry.id) === id;
            }
            return raw === id;
        });
    }
    function profileWindowWaitRemaining(appId) {
        if (sharedLauncher) return sharedLauncher.profileWindowWaitRemaining(appId);
        const id = String(appId);
        const wait = awaitingWindows.find(request => request.appId === id);
        if (!wait || hasVisibleProfileWindow(id)) return 0;
        const elapsed = Date.now() - wait.acceptedAt;
        return elapsed < 0 ? 0 : Math.max(0, profileWindowTimeout - elapsed);
    }
    function hasRecentDispatch(appId) {
        if (sharedLauncher) return sharedLauncher.hasRecentDispatch(appId);
        pruneWindowWaits(Date.now());
        return recentDispatches.some(item => item.appId === appId);
    }
    function pruneWindowWaits(now) {
        const gestures = recentDispatches.filter(item => now >= item.dispatchedAt
            && now - item.dispatchedAt < Qt.styleHints.mouseDoubleClickInterval
            && !hasVisibleProfileWindow(item.appId, exactAppIds));
        if (gestures.length !== recentDispatches.length) recentDispatches = gestures;
        const pending = awaitingWindows.filter(request => now >= request.acceptedAt
            && now - request.acceptedAt < profileWindowTimeout
            && !hasVisibleProfileWindow(request.appId));
        if (pending.length !== awaitingWindows.length) awaitingWindows = pending;
    }
    Timer {
        interval: 1000
        repeat: true
        running: launcher.awaitingWindows.length > 0 || launcher.recentDispatches.length > 0
        onTriggered: launcher.pruneWindowWaits(Date.now())
    }
    function hasPendingProfile(appId) {
        if (sharedLauncher) return sharedLauncher.hasPendingProfile(appId);
        const id = String(appId);
        return (activeProfile !== null && activeProfile.appId === id)
            || (drainingProfile !== null && drainingProfile.appId === id)
            || queuedProfiles.some(request => request.appId === id)
            || profileWindowWaitRemaining(id) > 0;
    }
    function expireQueuedProfiles(now) {
        // A request still waiting for the helper has not launched anything.
        // Never dispatch an old click after the user's launch feedback expires.
        const expired = queuedProfiles.filter(request => now < request.queuedAt
            || now - request.queuedAt >= profileQueueTimeout);
        if (!expired.length) return;
        queuedProfiles = queuedProfiles.filter(request => !expired.includes(request));
        for (const request of expired)
            reportProfileResult(request, "failed", "앱 실행 대기 시간이 지났습니다. 다시 시도해 주세요.");
    }
    Timer {
        interval: 1000
        repeat: true
        running: launcher.queuedProfiles.length > 0
        onTriggered: launcher.expireQueuedProfiles(Date.now())
    }
    function flushProfiles() {
        expireQueuedProfiles(Date.now());
        if (profileBusy || !profileTransport.item || queuedProfiles.length === 0) return;
        const request = queuedProfiles[0];
        if (!profileTransport.item.available) return;
        // Keep the desktop identity out of the App Lab protocol payload.
        // Set the owner before starting the asynchronous transport.
        activeProfile = request;
        profileBusy = true;
        if (profileTransport.item.run(++launchToken, request.payload)) {
            queuedProfiles = queuedProfiles.slice(1);
        } else {
            activeProfile = null;
            profileBusy = false;
            queuedProfiles = queuedProfiles.slice(1);
            reportProfileResult(request, "failed", "앱 실행 요청을 시작하지 못했습니다. 다시 시도해 주세요.");
            Qt.callLater(flushProfiles);
        }
    }
    // Only read the selected app's small local files, once the user chooses to
    // style a launch. Clearing the path also discards the previous file's text.
    FileView {
        id: file
        preload: false
        blockLoading: true
        printErrors: false
    }

    function readFile(path: string): string {
        file.path = path;
        const text = file.text();
        file.path = "";
        return text;
    }

    function desktopEntryKeys(text: string): var {
        const keys = Object.create(null);
        let main = false;
        for (const raw of text.split("\n")) {
            const line = raw.trim();
            if (line.startsWith("[")) {
                main = line === "[Desktop Entry]";
                continue;
            }
            if (!main || line.startsWith("#")) continue;
            const separator = line.indexOf("=");
            if (separator > 0)
                keys[line.slice(0, separator).trim()] = line.slice(separator + 1).trim();
        }
        return keys;
    }

    function desktopSelection(entry: var): var {
        // DesktopEntry exposes neither DBusActivatable nor the source file.
        // Never turn an unresolved empty command into a silent execute().
        const id = entry.id;
        const raw = entry.execString.trim();
        if (!/^[A-Za-z0-9_.-]{1,200}$/.test(id) || !id.includes("."))
            return raw ? {} : null;

        if (id.includes("-")) {
            // A dash can be a literal dash or a directory separator. Use the
            // same XDG winner as the helper, not the first flat file on disk.
            const sources = Artwork.AppIcons.desktopSources;
            if (sources) {
                const row = sources[id];
                if (!row || typeof row.dbus !== "boolean" || row.terminal !== entry.runInTerminal
                        || row.execFingerprint !== Qt.md5(raw) || (!row.dbus && !raw)
                        || typeof row.desktopFile !== "string" || !row.desktopFile.startsWith("/"))
                    return null;
                return row;
            }
            // During startup or a failed scan, keep an unambiguously flat
            // app usable. Check only possible first directories, never guess
            // at every combination of dashes or trust a lower flat override.
            for (let i = id.indexOf("-"); i >= 0; i = id.indexOf("-", i + 1)) {
                if (i > 0 && StandardPaths.locate(StandardPaths.ApplicationsLocation,
                        id.slice(0, i), StandardPaths.LocateDirectory).toString()) return null;
            }
        }
        const location = StandardPaths.locate(StandardPaths.ApplicationsLocation, id + ".desktop").toString();
        if (!location) return raw ? {} : null;
        if (!location.startsWith("file:///")) return null;
        // FileView strips file:// but does not decode URL-escaped characters.
        const path = decodeURIComponent(location.slice(7));
        const keys = desktopEntryKeys(readFile("file://" + path));
        const dbus = String(keys.DBusActivatable || "").toLowerCase() === "true";
        const terminal = ["true", "1"].includes(String(keys.Terminal || "").toLowerCase());
        if (keys.Type !== "Application" || String(keys.Hidden || "").toLowerCase() === "true"
                || String(keys.NoDisplay || "").toLowerCase() === "true" || terminal !== entry.runInTerminal
                || (keys.Exec || "") !== raw || (!dbus && !raw)) return null;
        return {dbus: dbus, desktopFile: path};
    }

    function usesNativeExec(text: string, expectedExec: string): bool {
        const keys = desktopEntryKeys(text);
        return keys.Type === "Application" && keys.Exec === expectedExec
                && (!keys.DBusActivatable || keys.DBusActivatable === "false")
                && !keys["X-DBUS-StartupType"] && !keys["X-Flatpak"] && !keys["X-SnapInstanceName"]
                && keys["X-KDE-SubstituteUID"] !== "true" && keys.PrefersNonDefaultGPU !== "true";
    }

    function isBaseCommand(name: string, argv: var, execLine: string): bool {
        // No file or URL is passed when the drawer opens an app. Quickshell
        // already removes these standalone placeholders from its argv.
        if (argv.length !== 1 || (argv[0] !== name && argv[0] !== "/usr/bin/" + name))
            return false;
        const raw = execLine.trim().split(/ +/);
        return raw[0] === argv[0] && (raw.length === 1 || (raw.length === 2 && /^%[fFuU]$/.test(raw[1])));
    }

    function styledCommand(entry: DesktopEntry, flavour: string): var {
        const id = /^org\.kde\.(dolphin|gwenview|okular|konsole)$/.exec(entry.id);
        if (!id || entry.runInTerminal || !["Strawberry", "Cream", "Lavender", "Mint"].includes(flavour))
            return null;
        if (!isBaseCommand(id[1], entry.command, entry.execString))
            return null;
        const nativePath = "/usr/bin/" + id[1];
        if (StandardPaths.findExecutable(entry.command[0]).toString() !== "file://" + nativePath)
            return null;

        // Quickshell does not expose DBusActivatable. Inspect the highest-
        // priority desktop file and keep personal overrides on their own route.
        const filename = entry.id + ".desktop";
        const source = StandardPaths.locate(StandardPaths.ApplicationsLocation, filename).toString();
        if (source !== "file:///usr/share/applications/" + filename)
            return null;
        if (!usesNativeExec(readFile(source), entry.execString))
            return null;

        const style = Quickshell.shellPath("../apps/styles/" + flavour + (dark ? "Dark" : "") + ".qss");
        return readFile(style) ? [nativePath, "-stylesheet", style] : null;
    }

    function launch(entry: var, enabled: bool, flavour: string): void {
        launchWithResult(entry, enabled, flavour, null);
    }
    function launchWithResult(entry: var, enabled: bool, flavour: string, callback: var): void {
        if (sharedLauncher) {
            if (!originId) originId = sharedLauncher.registerOrigin();
            sharedLauncher.launchFor(entry, enabled, flavour, originId, callback);
            return;
        }
        launchFor(entry, enabled, flavour, 0, callback);
    }
    function launchFor(entry: var, enabled: bool, flavour: string, origin: int, callback: var): void {
        // Also expire old observation records before accepting a deliberate
        // new request for an ID whose previous window never appeared.
        pruneWindowWaits(Date.now());
        if (!entry || hasPendingProfile(entry.id)) {
            // Preserve silent suppression; never inherit the first click's result.
            settleLaunch({callback: callback}, "failed");
            return;
        }
        const request = {origin: origin, appId: String(entry.id),
            appName: String(entry.name || entry.id), callback: callback};
        const savedId = Object.prototype.hasOwnProperty.call(Artwork.AppIcons.profiles, entry.id)
            ? Artwork.AppIcons.profiles[entry.id] : "";
        // DesktopEntry.execute() ignores Terminal and metadata field codes.
        // Keep the ordinary launch path (including file-less %F/%U) intact.
        // The helper re-resolves this desktop ID. Never pass Exec as a command.
        const realDesktop = !savedId && entry instanceof DesktopEntry;
        const selected = realDesktop ? desktopSelection(entry) : {};
        if (!selected) {
            if (entry.id.includes("-") && entry.id.includes(".")) Artwork.AppIcons.requestDesktopSources();
            reportProfileResult(request, "failed", "앱 실행 항목을 확인하지 못했습니다. 잠시 후 다시 선택해 주세요.");
            return;
        }
        const dbus = selected.dbus === true;
        if (dbus && !StandardPaths.findExecutable("gapplication").toString()) {
            reportProfileResult(request, "failed", "이 앱을 열려면 D-Bus 실행 도구(gapplication)가 필요합니다.");
            return;
        }
        // Quickshell drops %k and gio launch loses the desktop filename.
        // Let the helper expand it from the installed entry, never QML input.
        // Each %% is a literal percent, not a desktop location field.
        const needsLocation = realDesktop && !dbus && /%k/.test(entry.execString.replace(/%%/g, ""));
        const gio = realDesktop && !dbus && /%[ic%]/.test(entry.execString)
            && StandardPaths.findExecutable("gio").toString() !== "";
        const desktop = realDesktop && (dbus || entry.runInTerminal
            || ((needsLocation || gio) && /^[A-Za-z0-9_.-]{1,200}$/.test(entry.id)));
        if (savedId || desktop) {
            if (queuedProfiles.length >= 8) {
                reportProfileResult(request, "failed", "앱 실행 요청이 많습니다. 잠시 후 다시 눌러 주세요.");
                return;
            }
            const payload = savedId ? {op: "launch", appId: savedId, dark: dark}
                : {op: "launch-desktop", appId: entry.id, terminal: entry.runInTerminal,
                   execFingerprint: Qt.md5(entry.execString.trim())};
            if (dbus) {
                payload.dbus = true;
                payload.desktopFile = selected.desktopFile;
            }
            request.queuedAt = Date.now();
            request.payload = payload;
            queuedProfiles = queuedProfiles.concat([request]);
            flushProfiles();
            return;
        }
        const command = enabled && realDesktop ? styledCommand(entry, flavour) : null;
        if (command) {
            Quickshell.execDetached({command: command, workingDirectory: entry.workingDirectory});
            settleLaunch(request, "dispatched");
            return;
        }
        if (realDesktop) {
            // execute() has no failure signal. Check only Quickshell's parsed
            // program, never arguments or whether a window appeared. Relative
            // paths with a slash resolve under the entry's Path, not our cwd.
            const program = entry.command[0];
            if (!program || ((program.startsWith("/") || !program.includes("/"))
                    && !StandardPaths.findExecutable(program).toString())) {
                reportProfileResult(request, "failed", "실행 파일 오류. 앱 설치 상태를 확인해 주세요.");
                return;
            }
        }
        // Detached routes have no receipt from the app or compositor.
        entry.execute();
        settleLaunch(request, "dispatched");
    }
}
