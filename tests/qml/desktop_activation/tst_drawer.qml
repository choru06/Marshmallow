// SPDX-License-Identifier: MIT
// Run by tests/test_desktop_activation.py under an isolated HOME and XDG roots.
pragma ComponentBehavior: Bound
import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
import ActivationFixture
import "shell" as Shell
import "shell/app-icons" as Artwork
import "shell/app-launch" as Launch

Item {
    id: root
    width: 800
    height: 800
    DrawerIO { id: io }
    DesktopEntry { id: entry }
    Shell.DockTestTheme {
        id: testTheme
        property color stroke: "#d4b4bd"
        property var recentApps: []
        property var favoriteFolders: []
        motionEnabled: false
        fades: false
    }
    Component {
        id: sceneComponent
        Shell.DockState {
            id: output
            property var pinnedEntries: []
            property bool dockBlurAvailable: false
            property color dockColor: testTheme.paper
            property string homeAction: ""
            anchors.fill: parent
            theme: testTheme
            targetScreen: root
            host: output
            legacyWindowState: null
            startHintTimer: Timer {}
            sheetVisible: page !== ""
            sheetItem: null
            actionRunning: false
            dockPanel: panel
            sharedAppLauncher: Launch.AppLauncher {}
            property var notices: []
            function showNotice(message, action) {
                output.islandNotice = message;
                output.notices = output.notices.concat([{message: message, action: action}]);
            }
            Shell.DockScene { id: panel; scene: output }
        }
    }
    Component { id: drawer; Shell.Launcher { anchors.fill: parent } }
    Component { id: spy; SignalSpy { signalName: "profileLaunchAccepted" } }

    TestCase {
        name: "DesktopActivation"
        when: windowShown

        function runHelper(worker) {
            verify(worker.running);
            worker.started();
            const result = io.run(worker.command);
            worker.stdout.text = result.output;
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(result.code, 0);
            compare(result.code, 0, result.output + result.error);
            wait(0);
        }
        function initTestCase() {
            failOnWarning(/.*/);
            TestFileStore.files = io.files();
            const scan = findChild(Artwork.AppIcons, "appIconOverrideScan");
            const worker = findChild(scan, "bridgeWorker");
            const request = JSON.parse(worker.command[3]);
            compare(request.op, "overrides");
            compare(request.includeDesktopSources, true);
            runHelper(worker);
            tryCompare(scan, "running", false);
        }
        function init() {
            testTheme.recentApps = ["previous"];
        }
        function clickEntry(scene, pinned) {
            let tile, page;
            if (pinned) {
                scene.pinnedEntries = [{entry: entry, pinned: true, running: ""}];
                scene.revealDock(false, true);
                waitForRendering(scene);
                tile = findChild(scene, "pinned-" + entry.id);
            } else {
                scene.page = "apps";
                page = createTemporaryObject(drawer, scene, {stateModel: scene});
                verify(!!page);
                waitForRendering(page);
                tile = findChild(page, "appTile-0");
            }
            verify(tile && tile.visible && tile.enabled);
            mouseClick(tile);
            compare(scene.page, "");
            if (page) {
                page.destroy();
                wait(0);
            }
        }
        function test_retry_data() {
            return [{tag: "drawer-PATH", pinned: false}, {tag: "dock-absolute", pinned: true}];
        }
        function test_retry(data) {
            const program = io.retryProgram(data.pinned, false);
            entry.id = data.pinned ? "MallowDockRetry" : "MallowDrawerRetry";
            entry.name = "복구 예제";
            entry.execString = (data.pinned ? '"' + program + '"' : program) + " %U";
            entry.command = [program];
            entry.executions = 0;
            DesktopEntries.applications.values = [entry];
            const scene = createTemporaryObject(sceneComponent, root);
            verify(!!scene);
            const failed = createTemporaryObject(spy, root, {target: scene.appLauncher, signalName: "launchFailed"});
            verify(failed.valid);
            clickEntry(scene, data.pinned);
            compare(failed.count, 1);
            compare(testTheme.recentApps, ["previous"], "a missing executable never enters history");
            compare(failed.signalArguments[0][0], entry.id);
            compare(entry.executions, 0);
            compare(scene.pendingLaunch, null);
            verify(!findChild(scene, "dockLaunchFeedback").running);
            verify(!scene.appLauncher.hasPendingProfile(entry.id));
            verify(scene.islandNotice.includes(entry.name) && scene.islandNotice.includes("실행 파일"));
            verify(!scene.islandNotice.includes(program));
            const errors = scene.notices.filter(row => row.message === scene.islandNotice);
            compare(errors.length, 1);
            compare(errors[0].action.label, "다시 시도");
            compare(errors[0].action.name, "‘" + entry.name + "’ 실행 다시 시도");

            // Installing the missing program must neither auto-launch it nor
            // require reopening the drawer before using its surviving action.
            compare(io.retryProgram(data.pinned, true), program);
            wait(0);
            compare(entry.executions, 0);
            errors[0].action.run();
            compare(entry.executions, 1);
            compare(failed.count, 1);
            compare(scene.pendingLaunch.desktopId, entry.id);
            compare(scene.sharedAppLauncher.launchToken, 0);
            compare(testTheme.recentApps, data.pinned ? ["previous"] : [entry.id, "previous"],
                    "only a deliberate drawer retry enters history after the page closes");
        }
        function test_click_data() { return io.entries(); }
        function test_click(data) {
            if (data.appId.includes("-")) {
                const source = Artwork.AppIcons.desktopSources[data.appId];
                verify(!!source, data.appId);
                compare(source.desktopFile, data.path);
                compare(source.dbus, data.dbus);
            }
            entry.executions = 0;
            entry.id = data.appId;
            entry.execString = data.rawExec;
            DesktopEntries.applications.values = [entry];
            const scene = createTemporaryObject(sceneComponent, root);
            verify(!!scene);
            const owner = scene.sharedAppLauncher;
            const accepted = createTemporaryObject(spy, root, {target: scene.appLauncher});
            verify(accepted.valid);
            clickEntry(scene, data.pinned);
            compare(testTheme.recentApps, ["previous"], "enqueueing a helper is not acceptance");
            const worker = findChild(owner, "appLabProcess");
            compare(entry.executions, 0, "must not execute fallback");
            tryCompare(worker, "running", true);
            const request = JSON.parse(worker.command[3]);
            compare(request.op, "launch-desktop");
            compare(request.appId, data.appId);
            compare(request.terminal, false);
            if (data.dbus) {
                compare(request.dbus, true);
                compare(request.desktopFile, data.path);
            } else {
                // The helper resolves %k from the desktop ID, never from a supplied path.
                compare(request.dbus, undefined);
                compare(request.desktopFile, undefined);
            }
            compare(request.execFingerprint, Qt.md5(data.rawExec));
            runHelper(worker);
            compare(accepted.count, 1);
            compare(testTheme.recentApps, data.pinned ? ["previous"] : [data.appId, "previous"],
                    "only a drawer acceptance enters history, even without a visible window");
            compare(accepted.signalArguments[0][0], data.appId);
            compare(owner.launchToken, 1);
            compare(owner.queuedProfiles.length, 0);
            verify(!worker.running && !owner.profileBusy);
            compare(entry.executions, 0);
        }
    }
}
