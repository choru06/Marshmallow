// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell/app-launch" as AppLaunch
import "../../companion-shell/app-icons" as Artwork

Item {
    id: root
    Component { id: launcherComponent; AppLaunch.AppLauncher {} }
    Component { id: spyComponent; SignalSpy {} }
    TestCase {
        name: "SharedProfileLauncher"
        when: windowShown
        function init() {
            failOnWarning(/.*/);
            Artwork.AppIcons.profiles = {"a":"profile-a", "b":"profile-b"};
        }
        function cleanup() { Artwork.AppIcons.profiles = ({}); }
        function launcher(shared) {
            const object = createTemporaryObject(launcherComponent, root, {sharedLauncher: shared});
            verify(object !== null);
            return object;
        }
        function spy(target, signal) {
            const object = createTemporaryObject(spyComponent, root, {target:target, signalName:signal});
            verify(object.valid);
            return object;
        }
        function click(client, id) { client.launch({id:id, name:id}, false, ""); }
        function reply(process, payload) {
            process.stdout.text = JSON.stringify(payload);
            process.stdout.streamFinished();
            process.running = false;
            process.exited(payload.ok ? 0 : 1, 0);
        }
        function test_direct_pin_survives_output_removal_but_not_window_close() {
            const shared = launcher(null), left = launcher(shared), right = launcher(shared);
            const id = "org.example.Cold";
            let executions = 0;
            left.launch({id: id, execute: () => { ++executions; }}, false, "");
            compare(executions, 1);
            left.destroy();
            wait(0);
            verify(right.hasRecentDispatch(id));
            verify(!right.hasPendingProfile(id));
            shared.visibleAppIds = [id];
            shared.visibleAppIds = [];
            verify(!right.hasRecentDispatch(id), "closing a visible window permits immediate relaunch");
        }
        function test_menu_receipt_is_not_shared_with_a_duplicate_or_another_output() {
            const shared = launcher(null), left = launcher(shared), right = launcher(shared);
            tryVerify(() => findChild(shared, "appLabProcess") !== null);
            const process = findChild(shared, "appLabProcess");
            const outcomes = [];
            left.launchWithResult({id:"a"}, false, "", kind => outcomes.push("first:" + kind));
            left.launchWithResult({id:"a"}, false, "", kind => outcomes.push("repeat:" + kind));
            right.launchWithResult({id:"b"}, false, "", kind => outcomes.push("other:" + kind));
            compare(outcomes, ["repeat:failed"]);
            reply(process, {ok:true});
            compare(outcomes, ["repeat:failed", "first:accepted"]);
            tryVerify(() => JSON.parse(process.command[3]).appId === "profile-b");
            reply(process, {ok:false, message:"failed"});
            compare(outcomes, ["repeat:failed", "first:accepted", "other:failed"]);
        }
        function test_shared_queue_routes_result_and_uses_one_helper() {
            const shared = launcher(null), left = launcher(shared), right = launcher(shared);
            const acceptedLeft = spy(left, "profileLaunchAccepted");
            const acceptedRight = spy(right, "profileLaunchAccepted");
            const failedLeft = spy(left, "launchFailed");
            const failedRight = spy(right, "launchFailed");
            tryVerify(() => findChild(shared, "appLabProcess") !== null);
            const process = findChild(shared, "appLabProcess");
            verify(!findChild(left, "appLabProcess"));
            verify(!findChild(right, "appLabProcess"));
            click(left, "a"); click(right, "a"); click(right, "b");
            verify(right.hasPendingProfile("a"));
            compare(shared.queuedProfiles.length, 1);
            compare(JSON.parse(process.command[3]).appId, "profile-a");
            reply(process, {ok:true});
            compare(acceptedLeft.count, 1);
            compare(acceptedRight.count, 0);
            tryVerify(() => JSON.parse(process.command[3]).appId === "profile-b");
            reply(process, {ok:false, message:"failed"});
            compare(failedLeft.count, 0);
            compare(failedRight.count, 1);
            compare(failedRight.signalArguments[0][0], "b");
            verify(!left.hasPendingProfile("b"));
        }
        function test_success_does_not_release_until_window_appears() {
            const shared = launcher(null), left = launcher(shared), right = launcher(shared);
            tryVerify(() => findChild(shared, "appLabProcess") !== null);
            const process = findChild(shared, "appLabProcess");
            click(left, "a");
            reply(process, {ok:true});
            verify(right.hasPendingProfile("a"));
            verify(right.profileWindowWaitRemaining("a") > 0);
            click(right, "a");
            compare(shared.queuedProfiles.length, 0);
            verify(!process.running);
            click(right, "b");
            tryVerify(() => JSON.parse(process.command[3]).appId === "profile-b");
            reply(process, {ok:true});
            shared.visibleAppIds = ["a"];
            verify(!right.hasPendingProfile("a"));
            verify(right.hasPendingProfile("b"));
            click(right, "a");
            tryVerify(() => JSON.parse(process.command[3]).appId === "profile-a");
            reply(process, {ok:true});
            verify(!right.hasPendingProfile("a"), "an existing window allows a deliberate new window");
            shared.visibleAppIds = [];
            verify(!right.hasPendingProfile("a"), "closing the window cannot restore an old reservation");
        }
        function test_transport_recovery_resumes_other_output_without_replaying() {
            const shared = launcher(null), left = launcher(shared), right = launcher(shared);
            const unknownLeft = spy(left, "launchOutcomeUnknown");
            const unknownRight = spy(right, "launchOutcomeUnknown");
            const acceptedLeft = spy(left, "profileLaunchAccepted");
            const acceptedRight = spy(right, "profileLaunchAccepted");
            tryVerify(() => findChild(shared, "appLabProcess") !== null);
            const retired = findChild(shared, "appLabProcess");
            click(left, "a"); click(right, "b");
            retired.started();
            retired.running = false;
            retired.exited(0, 0);
            verify(right.hasPendingProfile("a"));
            click(right, "a");
            compare(shared.queuedProfiles.length, 1);
            compare(shared.queuedProfiles[0].appId, "b");
            compare(unknownLeft.count, 0);
            const drain = findChild(shared, "appLabDrainDeadline");
            verify(drain.running);
            drain.stop();
            drain.triggered();
            compare(unknownLeft.count, 1);
            compare(unknownLeft.signalArguments[0][0], "a");
            compare(unknownRight.count, 0);
            // The production availableChanged connection and deferred flush,
            // rather than an explicit test call, must dispatch the next app.
            tryVerify(() => {
                const worker = findChild(shared, "appLabProcess");
                return !!worker && worker !== retired && worker.running
                    && JSON.parse(worker.command[3]).appId === "profile-b";
            });
            verify(!right.hasPendingProfile("a"));
            compare(shared.queuedProfiles.length, 0);
            reply(findChild(shared, "appLabProcess"), {ok:true});
            compare(acceptedRight.count, 1);
            compare(acceptedRight.signalArguments[0][0], "b");
            compare(acceptedLeft.count, 0);
            compare(unknownLeft.count, 1);
        }
        function test_removed_output_does_not_cancel_shared_request() {
            const shared = launcher(null), removed = launcher(shared), other = launcher(shared);
            const otherAccepted = spy(other, "profileLaunchAccepted");
            tryVerify(() => findChild(shared, "appLabProcess") !== null);
            const process = findChild(shared, "appLabProcess");
            click(removed, "a"); click(other, "b");
            const oldOrigin = removed.originId;
            removed.destroy();
            wait(0);
            const reattached = launcher(shared);
            const accepted = spy(reattached, "profileLaunchAccepted");
            click(reattached, "a");
            verify(reattached.originId !== oldOrigin);
            compare(shared.queuedProfiles.length, 1);
            reply(process, {ok:true});
            compare(accepted.count, 0);
            tryVerify(() => JSON.parse(process.command[3]).appId === "profile-b");
            reply(process, {ok:true});
            compare(otherAccepted.count, 1);
            compare(accepted.count, 0);
            shared.visibleAppIds = ["a"];
            click(reattached, "a");
            tryVerify(() => JSON.parse(process.command[3]).appId === "profile-a");
            reply(process, {ok:true});
            compare(accepted.count, 1);
        }
    }
}
