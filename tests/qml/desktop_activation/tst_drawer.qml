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
            function showNotice(message) { output.islandNotice = message; }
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
            let tile;
            if (data.pinned) {
                scene.pinnedEntries = [{entry: entry, pinned: true, running: ""}];
                scene.revealDock(false, true);
                waitForRendering(scene);
                tile = findChild(scene, "pinned-" + data.appId);
            } else {
                scene.page = "apps";
                const page = createTemporaryObject(drawer, scene, {stateModel: scene});
                verify(!!page);
                waitForRendering(page);
                tile = findChild(page, "appTile-0");
            }
            verify(tile && tile.visible && tile.enabled);
            mouseClick(tile);
            compare(scene.page, "");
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
            compare(accepted.signalArguments[0][0], data.appId);
            compare(owner.launchToken, 1);
            compare(owner.queuedProfiles.length, 0);
            verify(!worker.running && !owner.profileBusy);
            compare(entry.executions, 0);
        }
    }
}
