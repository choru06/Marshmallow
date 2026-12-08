// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell
import "shell/window-state" as WindowState
import "shell/window-state/WindowStateLogic.js" as Logic

// The shell's per-screen window state: KWin's report first, the active task as fallback.
Item {
    id: root

    ShellScreen { id: left; name: "eDP-1"; x: 0; y: 0; width: 1280; height: 800 }
    ShellScreen { id: right; name: "HDMI-A-1"; x: 1280; y: 0; width: 1920; height: 1080 }
    WindowState.ActiveWindowState { id: first; screen: left }
    WindowState.ActiveWindowState { id: second; screen: right }

    readonly property QtObject feed: WindowState.KWinWindowFeed
    readonly property QtObject tasks: WindowState.ActiveWindowMonitor

    function line(screens, showing) {
        return JSON.stringify({ok: true, showingDesktop: showing === true, screens: screens});
    }
    function say(text) { feed.helper.stdout.read(text); }

    TestCase {
        name: "WindowState"
        when: windowShown

        function init() {
            root.say(root.line({}));
            root.tasks.expanded = false;
            root.tasks.fullscreen = false;
            root.tasks.activeScreen = Qt.rect(0, 0, 0, 0);
            root.tasks.activeAppId = "";
        }

        // C20: each output's app chip shows the app active on that output only.
        function test_active_app_belongs_to_its_own_output() {
            root.tasks.activeAppId = "org.kde.dolphin";
            root.tasks.activeScreen = Qt.rect(1280, 0, 1920, 1080);
            compare(first.activeAppId, "", "the app is on the other output");
            compare(second.activeAppId, "org.kde.dolphin");
            root.tasks.activeScreen = Qt.rect(0, 0, 1280, 800);
            compare(first.activeAppId, "org.kde.dolphin");
            compare(second.activeAppId, "");
            root.tasks.activeScreen = Qt.rect(0, 0, 0, 0);
            compare(first.activeAppId, "org.kde.dolphin", "an unknown screen keeps the single-output behaviour");
            compare(second.activeAppId, "org.kde.dolphin");
        }

        function test_output_selection_handles_rotation_negative_origins_and_removal() {
            const landscape = {name: "main", x: -1920, y: 0, width: 1920, height: 1080};
            const portrait = {name: "tablet", x: 0, y: -200, width: 800, height: 1280};
            const bounds = Qt.rect(40, 10, 700, 900);
            compare(Logic.outputAt(bounds, [landscape, portrait]), "tablet");
            compare(Logic.outputAt(Qt.rect(-100, 0, 200, 200), [landscape, portrait]), "tablet");
            compare(Logic.outputAt(Qt.rect(-1900, 10, 1000, 500), [landscape, portrait]), "main");
            compare(Logic.outputAt(bounds, [landscape, null]), "", "unplugged output is not selected");
            compare(Logic.outputAt(bounds, [{name: "tablet", x: 0, y: 0, width: 1280, height: 800}]), "tablet");
            compare(Logic.outputAt(Qt.rect(0, 0, 0, 0), [portrait]), "");
            compare(Logic.outputAt(Qt.rect(700, 1000, 500, 500), [portrait]), "tablet", "overlap fallback");
        }

        function test_parse_rejects_unusable_lines() {
            compare(Logic.parseLine("not json"), null);
            compare(Logic.parseLine("[]"), null);
            compare(Logic.parseLine('{"screens":{}}'), null);
            compare(Logic.parseLine('{"ok":true,"screens":[]}'), null);
            compare(Logic.parseLine('{"ok":false}').error, "unavailable");
            compare(Logic.parseLine('{"ok":false,"error":"scripting"}').error, "scripting");
            for (const entry of [
                {maximized: 1, fullscreen: true, windows: 2},
                {maximized: false, fullscreen: true, windows: -3},
                {maximized: false, fullscreen: true, windows: 1.5},
                {maximized: true, fullscreen: false, windows: 0},
                {maximized: false, fullscreen: true, windows: 0},
                null
            ]) compare(Logic.parseLine(root.line({a: entry})), null);
            compare(Logic.parseLine('{"ok":true,"screens":{}}'), null);
            const parsed = Logic.parseLine('{"ok":true,"showingDesktop":false,"screens":{"__proto__":{"maximized":true,"fullscreen":false,"windows":1}}}');
            verify(Object.prototype.hasOwnProperty.call(parsed.screens, "__proto__"));
            verify(!Object.prototype.hasOwnProperty.call(parsed.screens, "constructor"));
        }

        function test_screen_state_rules() {
            const feed = {ready: true, showingDesktop: false,
                          screens: {a: {maximized: true, fullscreen: false, windows: 2},
                                    b: {maximized: false, fullscreen: true, windows: 1}}};
            const a = Logic.screenState(feed, "a", {expanded: false});
            verify(a.expanded && !a.fullscreen && a.steady);
            compare(a.source, "kwin");
            const b = Logic.screenState(feed, "b", {});
            verify(b.expanded && b.fullscreen, "fullscreen also fills the screen");
            const missing = Logic.screenState(feed, "c", {expanded: true});
            verify(missing.expanded && !missing.steady, "a not-yet-reported output uses its own active-task fallback");
            compare(missing.source, "tasks");
            feed.screens.c = {maximized: false, fullscreen: false, windows: 0};
            verify(!Logic.screenState(feed, "c", {expanded: true}).expanded, "an observed empty output overrides fallback");
            feed.showingDesktop = true;
            verify(!Logic.screenState(feed, "a", {}).expanded, "Show Desktop hides every window");
            verify(!Logic.screenState(feed, "unreported", {expanded: true}).expanded, "Show Desktop also covers newly connected outputs");
            const fallback = Logic.screenState({ready: false}, "a", {expanded: true, fullscreen: true});
            verify(fallback.expanded && fallback.fullscreen && !fallback.steady);
            compare(fallback.source, "tasks");
            verify(!Logic.screenState(null, "a", {expanded: false, fullscreen: true}).fullscreen);
        }


        function test_hotplug_feed_uses_fallback_until_output_is_observed() {
            root.tasks.expanded = true;
            root.tasks.fullscreen = true;
            root.tasks.activeScreen = Qt.rect(1280, 0, 1920, 1080);
            root.say(root.line({"eDP-1": {maximized: false, fullscreen: false, windows: 0}}));
            verify(!first.expanded && first.focusIndependent);
            verify(second.fullscreen && !second.focusIndependent);
            root.say(root.line({"eDP-1": {maximized: false, fullscreen: false, windows: 0},
                                "HDMI-A-1": {maximized: false, fullscreen: false, windows: 0}}));
            verify(!second.fullscreen && second.focusIndependent);
        }

        function test_each_screen_follows_its_own_report() {
            root.say(root.line({"eDP-1": {maximized: true, fullscreen: false, windows: 2},
                                "HDMI-A-1": {maximized: false, fullscreen: false, windows: 1}}));
            verify(first.expanded && !first.fullscreen && first.focusIndependent);
            verify(!second.expanded);
            compare(first.source, "kwin");
            root.say(root.line({"eDP-1": {maximized: false, fullscreen: false, windows: 2},
                                "HDMI-A-1": {maximized: true, fullscreen: true, windows: 1}}));
            verify(!first.expanded);
            verify(second.expanded && second.fullscreen);
        }

        function test_focus_on_the_shell_does_not_matter() {
            root.say(root.line({"eDP-1": {maximized: true, fullscreen: false, windows: 1}}));
            // A shell sheet takes the keyboard: Plasma has no active task any more.
            root.tasks.expanded = false;
            root.tasks.activeScreen = Qt.rect(0, 0, 0, 0);
            verify(first.expanded);
        }

        function test_show_desktop_clears_the_state() {
            root.say(root.line({"eDP-1": {maximized: true, fullscreen: true, windows: 1}}));
            verify(first.fullscreen);
            root.say(root.line({"eDP-1": {maximized: false, fullscreen: false, windows: 0}}, true));
            verify(!first.expanded && !first.fullscreen);
            verify(first.report.showingDesktop);
        }

        function test_without_kwin_the_active_task_is_used() {
            root.say('{"ok":false,"error":"scripting"}');
            compare(root.feed.status, "scripting");
            compare(first.source, "tasks");
            verify(!first.focusIndependent);
            root.tasks.expanded = true;
            root.tasks.fullscreen = true;
            root.tasks.activeScreen = Qt.rect(1280, 0, 1920, 1080);
            verify(!first.expanded, "the active task fills the other screen");
            verify(second.expanded && second.fullscreen);
            root.say(root.line({"HDMI-A-1": {maximized: false, fullscreen: false, windows: 1}}));
            verify(!second.expanded, "KWin's report replaces the fallback as soon as it returns");
        }

        function test_retry_stays_available_after_long_kwin_outage() {
            root.feed.failures = 50;
            root.feed.helper.running = false;
            verify(root.feed.retry.running);
            compare(root.feed.retry.interval, 60000);
            root.feed.retry.stop();
            root.feed.helper.running = true;
            root.say(root.line({}));
            compare(root.feed.failures, 0);
            compare(root.feed.retry.interval, 1500);
        }

        function test_invalid_report_clears_stale_state() {
            root.say(root.line({"eDP-1": {maximized: true, fullscreen: true, windows: 1}}));
            verify(first.fullscreen);
            root.say(root.line({"eDP-1": {maximized: true, fullscreen: true, windows: -1}}));
            verify(!root.feed.ready);
            compare(first.source, "tasks");
            root.say(root.line({"eDP-1": {maximized: false, fullscreen: false, windows: 0}}));
            verify(root.feed.ready);
            verify(!first.fullscreen);
        }
        function test_helper_exit_falls_back_and_restarts() {
            root.say(root.line({"eDP-1": {maximized: true, fullscreen: false, windows: 1}}));
            verify(root.feed.ready);
            root.feed.helper.running = false;
            verify(!root.feed.ready, "a stopped helper never leaves stale state behind");
            compare(first.source, "tasks");
            root.say(root.line({"eDP-1": {maximized: true, fullscreen: true, windows: 1}}));
            verify(!root.feed.ready, "late data cannot revive a stopped helper");
            tryCompare(root.feed.helper, "running", true, 3000);
            root.say(root.line({"eDP-1": {maximized: true, fullscreen: false, windows: 1}}));
            verify(first.expanded);
            compare(root.feed.failures, 0);
        }
    }
}
