// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell
import "shell/app-icons" as Artwork

Item {
    id: root
    TestCase {
        name: "AppIconRefresh"
        when: windowShown
        function finish(request, payload, code, status) {
            const worker = findChild(request, "bridgeWorker");
            verify(worker);
            worker.stdout.text = payload === undefined ? '{"ok":true,"value":{},"icons":{},"profiles":{}}' : payload;
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(code === undefined ? 0 : code, status === undefined ? 0 : status);
        }
        function trigger(timer) {
            timer.stop();
            timer.triggered();
        }
        function test_catalog_burst_and_explicit_mutation() {
            const icons = Artwork.AppIcons;
            const original = findChild(icons, "appIconOriginalScan");
            const override = findChild(icons, "appIconOverrideScan");
            const reload = findChild(icons, "appIconOriginalReload");
            const overrideReload = findChild(icons, "appIconOverrideReload");
            verify(original && override && reload && overrideReload);
            verify(original.running && override.running, "initial discovery still starts immediately");
            finish(original);
            finish(override);
            tryVerify(() => !original.running && !override.running);

            // Actual catalogue signal path, not a separate implementation.
            for (let i = 0; i < 30; ++i) DesktopEntries.applicationsChanged();
            verify(!original.running && !override.running);
            verify(reload.running && overrideReload.running);
            compare(reload.interval, 180);
            compare(overrideReload.interval, 180);
            trigger(reload);
            trigger(overrideReload);
            verify(original.running && override.running);
            verify(!icons.refreshPending && !icons.overrideRefreshPending);

            // Another burst while scans are in flight is never lost.
            for (let i = 0; i < 30; ++i) DesktopEntries.applicationsChanged();
            trigger(reload);
            trigger(overrideReload);
            verify(icons.refreshPending && icons.overrideRefreshPending);
            finish(original);
            finish(override);
            tryVerify(() => reload.running && override.running);
            trigger(reload);
            verify(original.running);
            verify(!icons.refreshPending && !icons.overrideRefreshPending);
            finish(original);
            finish(override);
            tryVerify(() => !original.running && !override.running);
            verify(!reload.running && !overrideReload.running);
            verify(!original.running && !override.running);

            // A user-applied override doesn't wait for the catalogue debounce.
            DesktopEntries.applicationsChanged();
            icons.refreshOverrides();
            verify(override.running && !overrideReload.running && reload.running);
            icons.refreshOverrides();
            icons.refreshOverrides();
            verify(icons.overrideRefreshPending);
            finish(override);
            tryVerify(() => override.running && !icons.overrideRefreshPending);
            verify(!icons.overrideRefreshPending);
            finish(override);
            trigger(reload);
            finish(original);
            tryVerify(() => !original.running && !override.running);
            verify(!override.running && !overrideReload.running && !reload.running);
        }
        function test_desktop_sources_do_not_resurrect_an_old_catalogue() {
            const icons = Artwork.AppIcons;
            const scan = findChild(icons, "appIconOverrideScan");
            const reload = findChild(icons, "appIconOverrideReload");
            const original = findChild(icons, "appIconOriginalScan");
            if (scan.running) finish(scan);
            if (original.running) finish(original);
            tryVerify(() => !original.running && !scan.running);
            const daemon = scan.daemon;
            scan.daemon = "/opt/daemon";
            icons.refreshOverrides();
            scan.daemon = daemon;
            const command = findChild(scan, "bridgeWorker").command;
            compare(command[0], "python3");
            compare(JSON.parse(command[3]).includeDesktopSources, true);
            const payload = JSON.stringify({ok: true, icons: {}, profiles: {}, desktopSources: {
                "sub-org.example.Paint": {desktopFile: "/apps/sub/org.example.Paint.desktop",
                    terminal: false, dbus: true, execFingerprint: Qt.md5("")}
            }});
            finish(scan, payload);
            tryVerify(() => !scan.running);
            verify(icons.desktopSources["sub-org.example.Paint"].dbus);
            icons.refreshOverrides();
            DesktopEntries.applicationsChanged();
            compare(icons.desktopSources, null);
            finish(scan, payload);
            tryVerify(() => !scan.running);
            compare(icons.desktopSources, null, "a scan started before invalidation cannot publish old sources");
            trigger(reload);
            finish(scan, "", 1);
            tryVerify(() => !scan.running);
            compare(icons.desktopSources, null);
            icons.requestDesktopSources();
            verify(scan.running);
            finish(scan, '{"ok":true,"icons":{},"profiles":{},"desktopSources":{}}');
            tryVerify(() => !scan.running);
            compare(Object.keys(icons.desktopSources).length, 0);
            const originalReload = findChild(icons, "appIconOriginalReload");
            if (originalReload.running) trigger(originalReload);
            if (original.running) finish(original);
            tryVerify(() => !original.running);
        }
        function test_pack_switch_ignores_stale_reply_and_preserves_custom_overrides() {
            const icons = Artwork.AppIcons;
            const scan = findChild(icons,"appIconPackScan");
            const reload = findChild(icons,"appIconPackReload");
            icons.originals = ({editor:"file:///original.svg"});
            icons.overrides = ({editor:"file:///custom.svg"});
            const entry = {id:"editor",icon:"editor"};
            icons.iconMode = "custom";
            compare(icons.source(entry,"","application-x-executable"),"file:///custom.svg");
            icons.iconMode = "original";
            compare(icons.source(entry,"","application-x-executable"),"file:///original.svg");
            icons.iconMode = "pack";
            icons.selectedPack = "Dessert";
            trigger(reload);
            verify(scan.running);
            icons.selectedPack = "Second";
            trigger(reload);
            finish(scan,'{"ok":true,"theme":"Dessert","value":{"editor":"file:///stale.svg"}}');
            tryVerify(() => scan.running && icons.requestedPack === "Second");
            compare(icons.source(entry,"","application-x-executable"),"file:///original.svg");
            finish(scan,'{"ok":true,"theme":"Second","value":{"editor":"file:///second.svg"}}');
            tryCompare(icons,"packState","ready");
            compare(icons.source(entry,"","application-x-executable"),"file:///second.svg");
            icons.overlayCustom = true;
            compare(icons.source(entry,"","application-x-executable"),"file:///custom.svg");
            icons.overlayCustom = false;
            icons.acceptPack({ok:true,theme:"Second",value:{editor:"https://example.com/bad.svg"}},"Second");
            compare(icons.packState,"error");
            compare(icons.source(entry,"","application-x-executable"),"file:///second.svg");
            icons.iconMode = "custom";
            compare(icons.source(entry,"","application-x-executable"),"file:///custom.svg");
            icons.selectedPack = "";
            icons.loadedPack = "";
            icons.packIcons = ({});
        }
        function test_failed_scans_keep_confirmed_icons_and_wait_for_exit() {
            const icons = Artwork.AppIcons;
            const original = findChild(icons, "appIconOriginalScan");
            const override = findChild(icons, "appIconOverrideScan");
            // Also allow this test to run in isolation with startup scans.
            if (original.running) finish(original);
            if (override.running) finish(override);
            tryVerify(() => !original.running && !override.running);
            icons.originals = ({old:"file:///old.svg"});
            icons.overrides = ({old:"file:///override.svg"});
            icons.profiles = ({old:"fixture"});
            icons.refreshPending = true;
            icons.flushOriginals();
            icons.refreshOverrides();
            const worker = findChild(original, "bridgeWorker");
            worker.stdout.text = '{"ok":true,"value":{"new":"file:///new.svg"}}';
            worker.stdout.streamFinished();
            wait(10);
            compare(icons.originals.old, "file:///old.svg");
            verify(original.running);
            worker.running = false;
            worker.exited(1, 0);
            finish(override, '{"ok":true,"icons":{"new":"file:///new.svg"},"profiles":{}}', 1, 0);
            tryVerify(() => !original.running && !override.running);
            compare(icons.originals.old, "file:///old.svg");
            compare(icons.overrides.old, "file:///override.svg");
            compare(icons.profiles.old, "fixture");
            icons.refreshPending = true;
            icons.flushOriginals();
            icons.refreshOverrides();
            finish(original, '{"ok":true,"value":{"new":"file:///new.svg"}}');
            finish(override, '{"ok":true,"icons":{},"profiles":{}}');
            tryVerify(() => !original.running && !override.running);
            compare(icons.originals.new, "file:///new.svg");
            compare(Object.keys(icons.overrides).length, 0);
            compare(Object.keys(icons.profiles).length, 0);
        }
    }
}
