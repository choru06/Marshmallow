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
        function finish(worker) {
            worker.running = false;
            worker.exited(0, 0);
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
            wait(0);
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
            tryCompare(override, "running", true);
            verify(!icons.overrideRefreshPending);
            finish(override);
            trigger(reload);
            finish(original);
            wait(0);
            verify(!override.running && !overrideReload.running && !reload.running);
        }
    }
}
