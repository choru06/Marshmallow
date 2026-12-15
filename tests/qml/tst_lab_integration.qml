// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell
import "../../companion-shell/app-icons" as Artwork
import "../../companion-shell/app-launch" as Launch

Item {
    width: 300
    height: 300
    DesktopEntry { id: paint }
    DesktopEntry { id: other }
    Launch.AppLauncher { id: launcher }
    SignalSpy { id: failed; target: launcher; signalName: "launchFailed" }
    TestCase {
        name: "AppLabIntegration"
        when: windowShown
        function init() {
            paint.id = "example.Paint";
            paint.name = "Paint";
            paint.icon = "fixture-icon";
            paint.startupClass = "paint-window";
            paint.executions = 0;
            paint.runInTerminal = false;
            paint.execString = "true";
            paint.command = ["true"];
            other.id = "example.Other";
            other.name = "Other";
            other.execString = "true";
            other.command = ["true"];
            other.icon = "fixture-icon";
            other.executions = 0;
            DesktopEntries.applications.values = [paint, other];
            Artwork.AppIcons.originals = {"fixture-icon": "file:///original.svg"};
            Artwork.AppIcons.overrides = {};
            Artwork.AppIcons.profiles = {};
            launcher.queuedProfiles = [];
            launcher.awaitingWindows = [];
            launcher.profileBusy = false;
            launcher.activeProfile = null;
            launcher.dark = false;
            failed.clear();
        }
        function cleanup() {
            // A failed assertion must not leave a queued fixture process for
            // the next case. Drop queued requests, then finish only the active one.
            launcher.queuedProfiles = [];
            const helper = process();
            if (helper && helper.running) finish({ok:false,message:"fixture cleanup"});
            launcher.activeProfile = null;
            launcher.profileBusy = false;
        }
        function process() { return findChild(launcher, "appLabProcess"); }
        function finish(result) {
            const helper = process();
            verify(helper !== null);
            helper.running = false;
            helper.stdout.text = JSON.stringify(result);
            helper.stdout.streamFinished();
            helper.exited(result.ok ? 0 : 1, 0);
            wait(10);
        }
        function test_overrides_use_app_identity_not_shared_original_icon() {
            Artwork.AppIcons.overrides = {"example.Paint": "file:///generated.svg"};
            compare(Artwork.AppIcons.source(paint, "", "apps"), "file:///generated.svg");
            compare(Artwork.AppIcons.source(other, "", "apps"), "file:///original.svg");
            compare(Artwork.AppIcons.windowSource({appId: "example.Paint.desktop"}), "file:///generated.svg");
            compare(Artwork.AppIcons.windowSource({appId: "paint-window"}), "file:///generated.svg");
            Artwork.AppIcons.overrides = {};
            compare(Artwork.AppIcons.source(paint, "", "apps"), "file:///original.svg");
        }
        function test_original_launch_stays_on_desktop_entry_route() {
            launcher.launch(paint, false, "Mint");
            compare(paint.executions, 1);
            compare(launcher.queuedProfiles.length, 0);
        }
        function test_unresolved_empty_command_reports_failure_instead_of_executing() {
            paint.execString = "";
            paint.command = [];
            launcher.launch(paint, false, "Mint");
            compare(paint.executions, 0);
            compare(failed.count, 1);
            compare(failed.signalArguments[0][0], paint.id);
            verify(!launcher.hasPendingProfile(paint.id));
        }
        function test_terminal_request_uses_only_catalog_identity_and_never_retries_directly() {
            paint.runInTerminal = true;
            paint.execString = "paint --flag %F";
            paint.command = ["paint", "--flag"];
            launcher.launch(paint, true, "Mint");
            compare(paint.executions, 0);
            tryVerify(() => process() && process().running);
            const payload = JSON.parse(process().command[3]);
            compare(payload.op, "launch-desktop");
            compare(payload.appId, paint.id);
            compare(payload.terminal, true);
            compare(payload.execFingerprint, Qt.md5(paint.execString));
            verify(!process().command[3].includes(paint.execString));
            launcher.launch(paint, false, "");
            compare(launcher.queuedProfiles.length, 0);
            finish({ok: false, message: "터미널을 찾지 못했습니다."});
            compare(failed.count, 1);
            compare(failed.signalArguments[0][0], paint.id);
            compare(paint.executions, 0);
        }
        function test_object_property_names_are_not_saved_profiles() {
            paint.id = "constructor";
            launcher.launch(paint, false, "Mint");
            compare(paint.executions, 1);
            compare(launcher.queuedProfiles.length, 0);
        }
        function test_saved_profiles_are_serialized_with_original_casing_and_current_dark_mode() {
            tryVerify(() => process() !== null);
            Artwork.AppIcons.profiles = {"example.Paint": "example.Paint", "example.Other": "example.Other"};
            launcher.dark = true;
            launcher.launch(paint, true, "Mint");
            launcher.launch(other, false, "Cream");
            const request = JSON.parse(process().command[3]);
            compare(request.op, "launch");
            compare(request.appId, "example.Paint");
            compare(request.dark, true);
            compare(request.profile, undefined, "normal launches use the backend's saved profile");
            compare(launcher.queuedProfiles.length, 1);
            compare(paint.executions, 0);
            finish({ok: true});
            compare(JSON.parse(process().command[3]).appId, "example.Other");
            finish({ok: true});
            compare(launcher.profileBusy, false);
            compare(launcher.queuedProfiles.length, 0);
        }
        function test_failed_saved_launch_is_reported_without_falling_back_or_double_launching() {
            Artwork.AppIcons.profiles = {"example.Paint": "example.Paint"};
            launcher.launch(paint, false, "Mint");
            finish({ok: false, message: "실행 설정을 원복해 주세요."});
            compare(failed.count, 1);
            compare(Array.from(failed.signalArguments[0]), ["example.Paint", "Paint", "실행 설정을 원복해 주세요."]);
            compare(paint.executions, 0);
        }
        function test_queued_failures_report_their_own_desktop_identity() {
            Artwork.AppIcons.profiles = {"example.Paint": "example.Paint", "example.Other": "example.Other"};
            launcher.launch(paint, false, "Mint");
            launcher.launch(other, false, "Mint");
            finish({ok:false,message:"첫 실패"});
            compare(Array.from(failed.signalArguments[0]), ["example.Paint","Paint","첫 실패"]);
            compare(JSON.parse(process().command[3]).appId, "example.Other");
            finish({ok:false,message:"두 번째 실패"});
            compare(Array.from(failed.signalArguments[1]), ["example.Other","Other","두 번째 실패"]);
            compare(launcher.activeProfile, null);
            compare(launcher.profileBusy, false);
            compare(launcher.queuedProfiles.length, 0);
        }
        function test_case_distinct_desktop_ids_cannot_launch_or_theme_each_other() {
            other.id = "example.paint";
            Artwork.AppIcons.profiles = {"example.Paint": "example.Paint"};
            Artwork.AppIcons.overrides = {"example.Paint": "file:///generated.svg"};
            launcher.launch(other, false, "Mint");
            compare(other.executions, 1);
            compare(paint.executions, 0);
            compare(Artwork.AppIcons.source(other, "", "apps"), "file:///original.svg");
            compare(Artwork.AppIcons.entries["example.paint"], null, "ambiguous folded IDs do not resolve to an arbitrary app");
            compare(Artwork.AppIcons.windowSource({appId: "example.Paint.desktop"}), "file:///generated.svg");
            compare(Artwork.AppIcons.windowSource({appId: "example.paint.desktop"}), "file:///original.svg");
        }
    }
}
