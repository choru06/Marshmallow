// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell.Io
import "shell" as Shell

Item {
    id: root
    width: 800
    height: 600
    Component { id: configFactory; Shell.Config {} }
    Component {
        id: switchFactory
        Shell.NotifierState {
            theme: tests.config
            deviceState: devices
            serviceLoaded: devices.retainedShell || (shellEnabled && !devices.moduleFailed)
            serviceReady: shellEnabled && !devices.moduleFailed && !devices.waitForModule
            serviceFailed: shellEnabled && devices.moduleFailed
        }
    }
    Component {
        id: appearanceFactory
        Shell.AppearanceSettings {
            width: root.width
            theme: tests.config
            notificationState: tests.controller
            onSwitchNotifier: toShell => tests.controller.request(toShell)
        }
    }
    QtObject {
        id: devices
        property bool mutationBusy: false
        property int token: 0
        property int serial: 0
        property var lastResult: null
        property bool retainedShell: false
        property bool moduleFailed: false
        property bool waitForModule: false
        function beginMutation(owner) {
            if (mutationBusy) return 0;
            mutationBusy = true;
            token = ++serial;
            return token;
        }
        function finishMutation(ticket, result) {
            if (ticket !== token) return;
            lastResult = result;
            token = 0;
            mutationBusy = false;
        }
        function forget(owner) { token = 0; mutationBusy = false; }
    }
    TestCase {
        id: tests
        name: "NotificationProviderTransaction"
        when: windowShown
        property var config: null
        property var controller: null
        readonly property var bridge: controller ? controller.bridge : null
        function commandCount() { return bridge ? bridge.commands.length : 0; }
        function init() {
            failOnWarning(/.?/);
            TestFileStore.reset();
            TestFileStore.deferWrites = true;
            devices.mutationBusy = false;
            devices.token = 0;
            devices.lastResult = null;
            devices.retainedShell = false;
            devices.moduleFailed = false;
            devices.waitForModule = false;
            config = createTemporaryObject(configFactory, root);
            verify(config !== null);
            controller = createTemporaryObject(switchFactory, root);
            verify(controller !== null);
            compare(findChild(controller, "notifierBridge"), null);
        }
        function cleanup() {
            if (controller) controller.destroy();
            wait(0);
            if (config) config.destroy();
            wait(0);
            controller = null;
            config = null;
        }
        function initialShell() {
            verify(config.setOption("shellNotifications", true));
            TestFileStore.finishOne();
            wait(0);
            compare(controller.shellEnabled, true);
            TestFileStore.writes = [];
        }
        function save() { TestFileStore.finishOne(); wait(0); }
        function result(provider) { return {ok: true, value: {notifier: provider}}; }
        function finish(value) { bridge.complete(value); wait(0); }
        function test_failed_save_never_starts_a_native_handoff() {
            verify(controller.request(true));
            compare(commandCount(), 0);
            compare(controller.shellEnabled, false);
            TestFileStore.failWrites = true;
            save();
            compare(commandCount(), 0);
            compare(config.shellNotifications, false);
            compare(config.editingOptions.shellNotifications, false);
            compare(controller.shellEnabled, false);
            compare(controller.busy, false);
            compare(devices.mutationBusy, false);
            verify(controller.message.includes("저장하지 못해"));
        }
        function test_rejected_settings_and_existing_device_job_cannot_switch() {
            config.settingsWritable = false;
            verify(!controller.request(true));
            compare(TestFileStore.writes.length, 0);
            compare(commandCount(), 0);
            config.settingsWritable = true;
            devices.mutationBusy = true;
            verify(!controller.request(true));
            compare(TestFileStore.writes.length, 0);
            devices.mutationBusy = false;
            controller.preparing = true;
            verify(!controller.request(true));
            compare(commandCount(), 0);
        }
        function test_success_waits_for_saved_snapshot_and_loader_readiness() {
            devices.waitForModule = true;
            verify(controller.request(true));
            compare(config.shellNotifications, false);
            compare(commandCount(), 0);
            save();
            compare(config.shellNotifications, true);
            compare(commandCount(), 0, "a saved preference is not a ready native service");
            compare(bridge, null);
            devices.waitForModule = false;
            tryVerify(() => bridge !== null && bridge.running);
            compare(bridge.commands[0][3], "shell");
            verify(!controller.request(false), "a second output cannot interleave another handoff");
            finish(result("shell"));
            compare(controller.busy, false);
            compare(controller.recoveryNeeded, false);
            compare(devices.lastResult.value.notifier, "shell");
            compare(devices.mutationBusy, false);
        }
        function test_plasma_handoff_waits_until_shell_loader_releases_its_service() {
            initialShell();
            devices.retainedShell = true;
            verify(controller.request(false));
            save();
            compare(config.shellNotifications, false);
            compare(commandCount(), 0);
            devices.retainedShell = false;
            tryVerify(() => bridge !== null && bridge.running);
            compare(bridge.commands[0][3], "plasma");
            finish(result("plasma"));
            compare(controller.shellEnabled, false);
            compare(controller.busy, false);
        }
        function test_failed_native_handoff_restores_setting_and_previous_provider() {
            initialShell();
            verify(controller.request(false));
            save();
            finish({ok: false, message: "전환 실패"});
            compare(controller.shellEnabled, true, "the old shell service is re-enabled while restoring");
            compare(config.shellNotifications, false, "the saved value still awaits its compensating write");
            compare(commandCount(), 1);
            save();
            compare(config.shellNotifications, true);
            compare(commandCount(), 2);
            compare(bridge.commands[1][3], "shell");
            finish(result("shell"));
            compare(controller.busy, false);
            compare(controller.recoveryNeeded, false);
            compare(JSON.parse(TestFileStore.files[config.settingsPath]).shellNotifications, true);
            verify(controller.message.includes("이전 알림 방식으로 되돌렸습니다"));
        }
        function test_success_reply_with_wrong_owner_also_rolls_back() {
            verify(controller.request(true));
            save();
            finish(result("another-daemon"));
            compare(controller.phase, "restoring");
            save();
            compare(bridge.commands[1][3], "plasma");
            finish(result("plasma"));
            compare(config.shellNotifications, false);
            compare(controller.shellEnabled, false);
            compare(controller.recoveryNeeded, false);
        }
        function test_failed_restore_save_keeps_previous_session_and_offers_retry() {
            verify(controller.request(true));
            save();
            finish({ok: false});
            TestFileStore.failWrites = true;
            save();
            compare(bridge.commands[1][3], "plasma");
            finish(result("plasma"));
            compare(config.shellNotifications, true, "a failed restore must not pretend the disk changed");
            compare(controller.shellEnabled, false, "the live service still recovers in this session");
            verify(controller.recoveryNeeded);
            const appearance = createTemporaryObject(appearanceFactory, root);
            verify(appearance !== null);
            appearance.selectedSection = "behavior";
            compare(findChild(appearance, "shellNotificationsToggle").current, false);
            const retry = findChild(appearance, "retryNotificationRestore");
            verify(retry.visible && retry.enabled);
            TestFileStore.failWrites = false;
            retry.clicked();
            verify(controller.busy);
            save();
            compare(bridge.commands[2][3], "plasma");
            finish(result("plasma"));
            compare(config.shellNotifications, false);
            compare(controller.recoveryNeeded, false);
            compare(controller.runtimeOverride, -1);
            compare(JSON.parse(TestFileStore.files[config.settingsPath]).shellNotifications, false);
            appearance.destroy();
        }
        function test_failed_provider_restore_keeps_a_recovery_action() {
            verify(controller.request(true));
            save();
            finish({ok: false});
            save();
            finish({ok: false});
            compare(controller.busy, false);
            verify(controller.recoveryNeeded);
            compare(devices.mutationBusy, false);
            verify(controller.retryRestore());
            wait(0);
            compare(bridge.commands[2][3], "plasma", "an equivalent durable setting still retries the native service");
            finish(result("plasma"));
            compare(controller.recoveryNeeded, false);
        }
        function test_unrelated_queued_settings_survive_compensation() {
            verify(controller.request(true));
            config.setOption("memo", "알림을 바꿀 때도 보관");
            save();
            compare(TestFileStore.pending.length, 1);
            finish({ok: false});
            save();
            compare(config.memo, "알림을 바꿀 때도 보관");
            compare(commandCount(), 1, "an older unrelated save cannot prematurely begin compensation");
            save();
            compare(bridge.commands[1][3], "plasma");
            finish(result("plasma"));
            compare(config.memo, "알림을 바꿀 때도 보관");
            compare(config.shellNotifications, false);
            compare(config.optionsSaving, false);
        }
        function test_unavailable_shell_module_restores_before_starting_native_switch() {
            devices.moduleFailed = true;
            verify(controller.request(true));
            save();
            compare(controller.phase, "restoring");
            compare(commandCount(), 0);
            save();
            compare(commandCount(), 1);
            compare(bridge.commands[0][3], "plasma");
            finish(result("plasma"));
            compare(config.shellNotifications, false);
            compare(controller.recoveryNeeded, false);
        }
    }
}
